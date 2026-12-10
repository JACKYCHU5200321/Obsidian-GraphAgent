"""
父子两级切块模块（src.ingestion.chunker）。

设计意图（Small-to-Big 检索）：
- Parent 块按 H1/H2/H3 标题切分（大上下文）：保证模型读到完整的段落逻辑；
- Child 块按 300 字符 / 50 重叠切分（小片段）：向量语义更聚焦，相似度召回更精准。

【RAGAS 数据驱动的三项切块净化与粒度护栏】：
1. 剥离顶部 YAML 属性头（Frontmatter）：避免把 `tags / license / date` 元数据切成噪音块；
2. 自动合并「空洞父块（纯标题块）」：若某个 `#` 或 `##` 标题下紧跟子标题、中间无正文（< 30 字），
   自动向下合并到紧邻子章节开头，保留完整标题层级；
3. 超长父块限长拆分（MAX_PARENT_CHARS = 1800）：若某个章节无子标题却一口气写了三四千字长代码/列表，
   自动按 1500 字（重叠 150 字）拆分为适中父块，并在拆分出的后继块顶部补上 `[所属章节: ...]` 面包屑，
   确保每个父块都能被 Reranker 100% 完整读完，绝不因截断漏掉后半截知识点。
"""
import re
import uuid
from typing import Any

from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

# 仅匹配文档最顶部的 YAML Frontmatter（\A 锚定文件开头，绝不误删正文中的 --- 分割线）
_FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n.*?\r?\n---\s*(?:\r?\n|$)", re.DOTALL)

MIN_PARENT_BODY_CHARS = 30
MAX_PARENT_CHARS = 1800

parent_splitter = MarkdownHeaderTextSplitter(
    headers_to_split_on=[
        ("#", "header_1"),
        ("##", "header_2"),
        ("###", "header_3"),
    ],
    strip_headers=False,
)

# 当单个父块超过 MAX_PARENT_CHARS 时使用的二次限长分割器
parent_overflow_splitter = RecursiveCharacterTextSplitter(
    chunk_size=1500,
    chunk_overlap=150,
)

child_splitter = RecursiveCharacterTextSplitter(
    chunk_size=300,
    chunk_overlap=50,
)


def strip_yaml_frontmatter(markdown_text: str) -> str:
    """剥离 Markdown 顶部的 YAML Frontmatter 属性区。"""
    if not markdown_text:
        return ""
    return _FRONTMATTER_RE.sub("", markdown_text, count=1)


def _body_without_headers(chunk_text: str) -> str:
    """去掉所有以 # 开头的标题行后，返回剩余纯正文，用于判断该父块是否为『纯标题空壳』。"""
    lines = [
        line.strip()
        for line in chunk_text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return "".join(lines)


def _merge_hollow_parent_docs(raw_docs: list[Any]) -> list[tuple[str, dict[str, Any]]]:
    """将没有实质正文的「空洞标题父块」自动向下合并到紧邻的下一个章节。"""
    merged: list[tuple[str, dict[str, Any]]] = []
    pending_text = ""
    pending_meta: dict[str, Any] = {}

    for doc in raw_docs:
        text = doc.page_content.strip()
        if not text:
            continue

        body = _body_without_headers(text)
        if len(body) < MIN_PARENT_BODY_CHARS:
            pending_text = f"{pending_text}\n\n{text}".strip() if pending_text else text
            pending_meta = {**pending_meta, **(doc.metadata or {})}
            continue

        combined_text = f"{pending_text}\n\n{text}".strip() if pending_text else text
        combined_meta = {**pending_meta, **(doc.metadata or {})}
        merged.append((combined_text, combined_meta))
        pending_text = ""
        pending_meta = {}

    if pending_text:
        if merged:
            prev_text, prev_meta = merged[-1]
            merged[-1] = (f"{prev_text}\n\n{pending_text}".strip(), prev_meta)
        else:
            merged.append((pending_text, pending_meta))

    return merged


def _build_header_breadcrumb(headers_meta: dict[str, Any]) -> str:
    """把 {'header_1': 'A', 'header_2': 'B'} 拼成 'A > B' 章节面包屑，给超长拆分后继块补充语境。"""
    parts = [
        str(headers_meta[k]).strip()
        for k in ("header_1", "header_2", "header_3")
        if headers_meta.get(k)
    ]
    return " > ".join(parts)


def _cap_oversized_parents(
    merged_parents: list[tuple[str, dict[str, Any]]],
) -> list[tuple[str, dict[str, Any]]]:
    """
    对超过 MAX_PARENT_CHARS (1800 字) 的巨型父块进行二次限长拆分，
    并在不含标题行的后继分块顶部加上 `[所属章节: ...]` 上下文提示。
    """
    capped: list[tuple[str, dict[str, Any]]] = []
    for full_text, meta in merged_parents:
        if len(full_text) <= MAX_PARENT_CHARS:
            capped.append((full_text, meta))
            continue

        breadcrumb = _build_header_breadcrumb(meta)
        pieces = parent_overflow_splitter.split_text(full_text)
        for idx, piece in enumerate(pieces):
            clean_piece = piece.strip()
            if not clean_piece:
                continue
            if idx > 0 and breadcrumb and not clean_piece.lstrip().startswith("#"):
                clean_piece = f"[所属章节: {breadcrumb}]\n{clean_piece}"
            capped.append((clean_piece, meta))

    return capped


def split_markdown_parent_child(
    markdown_text: str,
    source_file: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把一篇 Markdown 净化、合并空壳并限长后，切分为 (parents, children) 两级结构。"""
    cleaned_markdown = strip_yaml_frontmatter(markdown_text)
    if not cleaned_markdown.strip():
        return [], []

    raw_parent_docs = parent_splitter.split_text(cleaned_markdown)
    merged_parents = _merge_hollow_parent_docs(raw_parent_docs)
    sized_parents = _cap_oversized_parents(merged_parents)

    parents: list[dict[str, Any]] = []
    children: list[dict[str, Any]] = []

    for p_idx, (full_context, headers_meta) in enumerate(sized_parents):
        parent_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{source_file}_p_{p_idx}"))
        parents.append(
            {
                "parent_id": parent_id,
                "source_file": source_file,
                "full_context": full_context,
                "headers": headers_meta,
            }
        )

        sub_docs = child_splitter.create_documents(
            texts=[full_context],
            metadatas=[{"parent_id": parent_id, "source_file": source_file}],
        )
        for c_idx, sub in enumerate(sub_docs):
            children.append(
                {
                    "child_id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{parent_id}_c_{c_idx}")),
                    "parent_id": parent_id,
                    "source_file": source_file,
                    "child_content": sub.page_content,
                }
            )

    return parents, children

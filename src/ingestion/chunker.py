"""
父子两级切块模块（src.ingestion.chunker）。

设计意图（Small-to-Big 检索）：
- Parent 块按 H1/H2 标题切分（大上下文）：保证模型读到完整的段落逻辑；
- Child 块按 300 字符 / 50 重叠切分（小片段）：向量语义更聚焦，相似度召回更精准。

【RAGAS 评测驱动的两项净化升级】：
1. 剥离顶部 YAML 属性头（Frontmatter）：避免把 `tags / license / date` 元数据单独切成无效块污染检索结果；
2. 自动合并「空洞父块（纯标题块）」：若某个 `#` 大标题下紧跟着 `##` 子标题、中间没有正文（去掉标题行后不足 30 字），
   自动将该大标题合并到下一个子章节开头，既保留标题层级上下文，又彻底消灭“只有一行标题没有干货”的噪音块。

幂等保障：
- parent_id 与 child_id 均采用 uuid5 确定性生成，重复入库同一文件会生成完全相同的 ID。
"""
import re
import uuid
from typing import Any

from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

# 仅匹配文档最顶部的 YAML Frontmatter（\A 锚定文件开头，绝不误删正文中的 --- 分割线）
_FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n.*?\r?\n---\s*(?:\r?\n|$)", re.DOTALL)

MIN_PARENT_BODY_CHARS = 30

parent_splitter = MarkdownHeaderTextSplitter(
    headers_to_split_on=[
        ("#", "header_1"),
        ("##", "header_2"),
    ],
    strip_headers=False,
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
    """
    将没有实质正文的「空洞标题父块」自动向下合并到紧邻的下一个章节。
    返回 [(merged_full_context, metadata_dict), ...]
    """
    merged: list[tuple[str, dict[str, Any]]] = []
    pending_text = ""
    pending_meta: dict[str, Any] = {}

    for doc in raw_docs:
        text = doc.page_content.strip()
        if not text:
            continue

        body = _body_without_headers(text)
        if len(body) < MIN_PARENT_BODY_CHARS:
            # 当前块只有标题或极短导语 → 暂存起来，准备拼到下一块开头
            pending_text = f"{pending_text}\n\n{text}".strip() if pending_text else text
            pending_meta = {**pending_meta, **(doc.metadata or {})}
            continue

        # 当前块有充足正文 → 把暂存的上级大标题拼在最前面
        combined_text = f"{pending_text}\n\n{text}".strip() if pending_text else text
        combined_meta = {**pending_meta, **(doc.metadata or {})}
        merged.append((combined_text, combined_meta))
        pending_text = ""
        pending_meta = {}

    # 边界兜底：若文档末尾残留了未合并的短块（或整篇笔记本来就很短）
    if pending_text:
        if merged:
            prev_text, prev_meta = merged[-1]
            merged[-1] = (f"{prev_text}\n\n{pending_text}".strip(), prev_meta)
        else:
            merged.append((pending_text, pending_meta))

    return merged


def split_markdown_parent_child(
    markdown_text: str,
    source_file: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把一篇 Markdown 净化后切分为 (parents, children) 两级结构。"""
    cleaned_markdown = strip_yaml_frontmatter(markdown_text)
    if not cleaned_markdown.strip():
        return [], []

    raw_parent_docs = parent_splitter.split_text(cleaned_markdown)
    merged_parents = _merge_hollow_parent_docs(raw_parent_docs)

    parents: list[dict[str, Any]] = []
    children: list[dict[str, Any]] = []

    for p_idx, (full_context, headers_meta) in enumerate(merged_parents):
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

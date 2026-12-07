"""
父子两级切块模块（src.ingestion.chunker）。

设计意图（Small-to-Big 检索）：
- Parent 块按 H1/H2 标题切分（大上下文）：保证模型读到完整的段落逻辑；
- Child 块按 300 字符 / 50 重叠切分（小片段）：向量语义更聚焦，相似度召回更精准。

幂等保障：
- parent_id 与 child_id 均采用 uuid5 确定性生成，重复入库同一文件会生成完全相同的 ID，
  避免产生重复冗余数据。
"""
import uuid
from typing import Any

from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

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


def split_markdown_parent_child(
    markdown_text: str,
    source_file: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把一篇 Markdown 切分为 (parents, children) 两级结构。"""
    parent_docs = parent_splitter.split_text(markdown_text)
    parents: list[dict[str, Any]] = []
    children: list[dict[str, Any]] = []

    for p_idx, p_doc in enumerate(parent_docs):
        full_context = p_doc.page_content.strip()
        if not full_context:
            continue

        parent_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{source_file}_p_{p_idx}"))
        parents.append(
            {
                "parent_id": parent_id,
                "source_file": source_file,
                "full_context": full_context,
                "headers": p_doc.metadata,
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

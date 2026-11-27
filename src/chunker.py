"""
父子两级切块（parent-child chunking）：把一篇 Markdown 笔记切成「大块（父）+ 小块（子）」。

设计意图（small-to-big 检索）：
- Parent 块按标题切（大片段）：保证模型拿到完整逻辑上下文，不因切太碎而断章取义；
- Child 块按 300 字符切（小片段）：向量语义更聚焦，检索时余弦相似度命中率更高。

检索时的配合：Child 进 Qdrant 做向量匹配，命中后通过 parent_id 回捞 Parent 全文（见 retriever.py）。
"""
import uuid
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

# 1. Parent 切分器：按 H1/H2 标题切，得到「每个标题段落」作为父块（strip_headers=False 保留标题文本）
parent_splitter = MarkdownHeaderTextSplitter(
    headers_to_split_on=[
        ("#", "header_1"),
        ("##", "header_2"),
    ],
    strip_headers=False
)

# 2. Child 切分器：把每个父块再按 300 字符 / 50 重叠切成小块（用于精准向量检索）
child_splitter = RecursiveCharacterTextSplitter(
    chunk_size=300,
    chunk_overlap=50
)

def split_markdown_parent_child(markdown_text: str, source_file: str) -> tuple[list[dict], list[dict]]:
    """把一篇 Markdown 切成父子两级，返回 (parents_data, children_data)。

    关键：ID 用 uuid5 根据「源文件 + 序号」确定性生成，且 child_id 由 parent_id 派生。
    这样同一文件重复切块会得到相同的 ID，配合入库前的 purge 实现幂等（重复入库不产生重复数据）。
    """
    parent_docs = parent_splitter.split_text(markdown_text)
    parents = []
    children = []

    for p_idx, p_doc in enumerate(parent_docs):
        full_context = p_doc.page_content.strip()
        if not full_context:
            continue

        # 父块 ID：确定性（uuid5）而非随机（uuid4），保证重复入库时 ID 稳定
        parent_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{source_file}_p_{p_idx}"))
        parents.append({
            "parent_id": parent_id,
            "source_file": source_file,
            "full_context": full_context,
            "headers": p_doc.metadata
        })

        # 针对当前父块做 Child 二次切分
        sub_docs = child_splitter.create_documents(
            texts=[full_context],
            metadatas=[{"parent_id": parent_id, "source_file": source_file}]
        )

        for c_idx, sub in enumerate(sub_docs):
            children.append({
                # child_id 由 parent_id 派生，天然带「属于哪个父块」的信息
                "child_id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{parent_id}_c_{c_idx}")),
                "parent_id": parent_id,
                "source_file": source_file,
                "child_content": sub.page_content
            })

    return parents, children

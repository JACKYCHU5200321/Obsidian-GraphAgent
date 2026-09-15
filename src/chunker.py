import uuid
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

# 1. 划分 Parent：按 H1/H2 分割
parent_splitter = MarkdownHeaderTextSplitter(
    headers_to_split_on=[
        ("#", "header_1"),
        ("##", "header_2"),
    ],
    strip_headers=False
)

# 2. 划分 Child：小粒度切片用于精准检索
child_splitter = RecursiveCharacterTextSplitter(
    chunk_size=300,
    chunk_overlap=50
)

def split_markdown_parent_child(markdown_text: str, source_file: str) -> tuple[list[dict], list[dict]]:
    """返回 (parents_data, children_data)"""
    parent_docs = parent_splitter.split_text(markdown_text)
    parents = []
    children = []

    for p_idx, p_doc in enumerate(parent_docs):
        full_context = p_doc.page_content.strip()
        if not full_context:
            continue

        parent_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{source_file}_p_{p_idx}"))
        parents.append({
            "parent_id": parent_id,
            "source_file": source_file,
            "full_context": full_context,
            "headers": p_doc.metadata
        })

        # 针对当前 Parent 进行 Child 二次切分
        sub_docs = child_splitter.create_documents(
            texts=[full_context],
            metadatas=[{"parent_id": parent_id, "source_file": source_file}]
        )

        for c_idx, sub in enumerate(sub_docs):
            children.append({
                "child_id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{parent_id}_c_{c_idx}")),
                "parent_id": parent_id,
                "source_file": source_file,
                "child_content": sub.page_content
            })

    return parents, children


# import uuid
# from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

# headers_to_split_on = [
#     ("#", "header_1"),
#     ("##", "header_2"),
#     ("###", "header_3"),
# ]

# header_splitter = MarkdownHeaderTextSplitter(
#     headers_to_split_on=headers_to_split_on,
#     strip_headers=False
# )

# recursive_splitter = RecursiveCharacterTextSplitter(
#     chunk_size=800,
#     chunk_overlap=100
# )

# def split_markdown_into_chunks(markdown_text: str) -> list[dict]:
#     """两级切块策略：Header 切分 + 800 Token 递归溢出切分"""
#     sections = header_splitter.split_text(markdown_text)
#     final_chunks = []
#     chunk_index = 0

#     for sec in sections:
#         content = sec.page_content.strip()
#         if not content:
#             continue

#         metadata = sec.metadata
#         # 如果内容较长，走二次切分
#         if len(content) > 800:
#             sub_docs = recursive_splitter.create_documents(
#                 texts=[content],
#                 metadatas=[metadata]
#             )
#             for sub in sub_docs:
#                 final_chunks.append({
#                     "chunk_index": chunk_index,
#                     "header_1": sub.metadata.get("header_1", ""),
#                     "header_2": sub.metadata.get("header_2", ""),
#                     "header_3": sub.metadata.get("header_3", ""),
#                     "content": sub.page_content
#                 })
#                 chunk_index += 1
#         else:
#             final_chunks.append({
#                 "chunk_index": chunk_index,
#                 "header_1": metadata.get("header_1", ""),
#                 "header_2": metadata.get("header_2", ""),
#                 "header_3": metadata.get("header_3", ""),
#                 "content": content
#             })
#             chunk_index += 1

#     return final_chunks
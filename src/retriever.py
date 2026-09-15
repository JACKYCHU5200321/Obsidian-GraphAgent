import logging
from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
from src.config import settings
from src.db import qdrant_client, document_parents, COLLECTION_NAME
from src.pipeline import get_embeddings

logger = logging.getLogger(__name__)

async def advanced_retrieve(query: str, selected_files: list[str] | None = None, top_k_children: int = 5) -> str:
    """两级检索：Child 向量匹配 -> 聚合并按序提取 Parent 全文"""
    # 1. 向量化用户 Query
    query_vectors = await get_embeddings([query])
    query_vec = query_vectors[0]

    # 2. 构造 Qdrant 范围过滤条件（支持针对单文件或多文件过滤）
    qdrant_filter = None
    if selected_files:
        if len(selected_files) == 1:
            qdrant_filter = Filter(must=[FieldCondition(key="source_file", match=MatchValue(value=selected_files[0]))])
        else:
            qdrant_filter = Filter(must=[FieldCondition(key="source_file", match=MatchAny(any=selected_files))])

    # 3. 搜索最相关的 Child 切片 (使用 Qdrant 新版 query_points API)
    response = await qdrant_client.query_points(
        collection_name=COLLECTION_NAME,
        query=query_vec,                    # 注意：新 API 参数名为 query，而非 query_vector
        query_filter=qdrant_filter,
        limit=top_k_children
    )
    search_result = response.points         # 从响应对象中提取 points 列表

    if not search_result:
        return ""

    # 4. 提取 parent_id 并保留相关性顺序进行去重
    parent_ids = list(dict.fromkeys([
        hit.payload["parent_id"] 
        for hit in search_result 
        if hit.payload and "parent_id" in hit.payload
    ]))

    # # 3. 搜索最相关的 Child 切片
    # search_result = await qdrant_client.search(
    #     collection_name=COLLECTION_NAME,
    #     query_vector=query_vec,
    #     query_filter=qdrant_filter,
    #     limit=top_k_children
    # )

    # if not search_result:
    #     return ""

    # # 4. 提取 parent_id 并保留相关性顺序进行去重
    # parent_ids = list(dict.fromkeys([hit.payload["parent_id"] for hit in search_result if "parent_id" in hit.payload]))

    # 5. 从 MongoDB 批量查询 Parent 原文
    cursor = document_parents.find({"parent_id": {"$in": parent_ids}})
    parents_map = {doc["parent_id"]: doc for doc in await cursor.to_list(length=len(parent_ids))}

    # 6. 依召回顺位拼接 Parent 文本并添加文档来源标示
    contexts = []
    for pid in parent_ids:
        if pid in parents_map:
            doc = parents_map[pid]
            contexts.append(f"【来源笔记: {doc['source_file']}】\n{doc['full_context']}")

    logger.info(f"Retrieved {len(search_result)} children matching {len(contexts)} unique parents.")
    return "\n\n---\n\n".join(contexts)
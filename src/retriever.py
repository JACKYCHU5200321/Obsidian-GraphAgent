"""
两级检索（small-to-big retrieval）：先在小块（Child）里做精准向量匹配，再回捞大块（Parent）原文。

流程：
1. 向量化用户问题；
2. Qdrant 里找最相关的 top_k 个 Child 块；
3. 从命中的 Child 提取 parent_id 并去重（保留相关性顺序）；
4. 回 MongoDB 批量取 Parent 原文；
5. 拼接成带来源标注的上下文返回给 LLM。

之所以「小搜大取」：小块向量语义聚焦、命中率高；大块保证模型拿到完整逻辑不脱节。
"""
import logging
from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
from src.db import qdrant_client, document_parents, COLLECTION_NAME
from src.pipeline import get_embeddings

logger = logging.getLogger(__name__)

async def advanced_retrieve(query: str, selected_files: list[str] | None = None, top_k_children: int = 5) -> str:
    """两级检索入口：返回拼好的本地笔记上下文文本（找不到则返回空串）。"""
    # 1. 向量化用户 Query（和入库时用同一个 embedding 模型，保证向量空间一致）
    query_vectors = await get_embeddings([query])
    query_vec = query_vectors[0]

    # 2. 构造 Qdrant 范围过滤：单文件用 MatchValue，多文件用 MatchAny，没选则不限制
    qdrant_filter = None
    if selected_files:
        if len(selected_files) == 1:
            qdrant_filter = Filter(must=[FieldCondition(key="source_file", match=MatchValue(value=selected_files[0]))])
        else:
            qdrant_filter = Filter(must=[FieldCondition(key="source_file", match=MatchAny(any=selected_files))])

    # 3. 搜索最相关的 Child 切片（新版 query_points API，参数名是 query 而非 query_vector）
    response = await qdrant_client.query_points(
        collection_name=COLLECTION_NAME,
        query=query_vec,
        query_filter=qdrant_filter,
        limit=top_k_children
    )
    search_result = response.points

    if not search_result:
        return ""

    # 4. 提取 parent_id 并按相关性顺序去重（dict.fromkeys 去重且保序，同一父块的多个子块只取一次）
    parent_ids = list(dict.fromkeys([
        hit.payload["parent_id"]
        for hit in search_result
        if hit.payload and "parent_id" in hit.payload
    ]))

    # 5. 回 MongoDB 批量查 Parent 原文
    cursor = document_parents.find({"parent_id": {"$in": parent_ids}})
    parents_map = {doc["parent_id"]: doc for doc in await cursor.to_list(length=len(parent_ids))}

    # 6. 依召回顺位拼接父块原文，并标注来源笔记
    contexts = []
    for pid in parent_ids:
        if pid in parents_map:
            doc = parents_map[pid]
            contexts.append(f"【来源笔记: {doc['source_file']}】\n{doc['full_context']}")

    logger.info(f"Retrieved {len(search_result)} children matching {len(contexts)} unique parents.")
    return "\n\n---\n\n".join(contexts)

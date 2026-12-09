"""
两级父子检索 + Rerank 重排序模块（src.agent.retriever）。

完整两阶段检索流水线：
1. 范围过滤：解析 selected_files 或递归匹配 target_folder 下的所有已索引文件；
2. 第一阶段（粗召回）：Qdrant 向量匹配捞出 Top-15 子块（放大网，保 Context Recall 召回率）；
3. 父块还原：按相关性顺序提取唯一 parent_id，从 MongoDB 批量回捞完整父块原文；
4. 第二阶段（精重排）：调用 Qwen3-Reranker-8B 对候选父块交叉打分，剔除低分凑数噪音，
   截取最精准的 Top-4 父块返回（保 Context Precision 精确率）。
"""
import logging
from typing import Any

from src.agent.reranker import rerank_parent_docs
from src.core.config import get_settings
from src.ingestion.pipeline import get_embeddings
from src.repositories.document_repo import DocumentRepository
from src.repositories.file_repo import FileRepository

logger = logging.getLogger(__name__)


async def _resolve_folder_files(target_folder: str, file_repo: FileRepository) -> list[str]:
    """根据目标文件夹路径（含子文件夹）筛选出已索引的文件路径列表。"""
    prefix = target_folder.strip().strip("/")
    if not prefix:
        return []

    indexed_docs = await file_repo.list_indexed_files(limit=2000)
    matched: list[str] = []
    for doc in indexed_docs:
        folder = (doc.get("folder_path") or "").strip().strip("/")
        if folder == prefix or folder.startswith(f"{prefix}/"):
            matched.append(doc["_id"])
    return matched


async def retrieve_ranked_parents(
    query: str,
    *,
    selected_files: list[str] | None = None,
    target_folder: str | None = None,
    top_k_children: int | None = None,
    top_n_parents: int | None = None,
    doc_repo: DocumentRepository | None = None,
    file_repo: FileRepository | None = None,
) -> list[dict[str, Any]]:
    """
    执行完整的「向量粗召回 → 父块去重回捞 → Reranker 精排过滤」，
    返回最终保留的父块文档列表（供线上问答与线下 RAGAS 评测 100% 同源复用）。
    """
    settings = get_settings()
    d_repo = doc_repo or DocumentRepository()
    f_repo = file_repo or FileRepository()
    candidate_k = top_k_children if top_k_children is not None else settings.RETRIEVE_CANDIDATE_CHILDREN

    folder_files: list[str] | None = None
    if not selected_files and target_folder and target_folder.strip():
        folder_files = await _resolve_folder_files(target_folder, f_repo)
        if not folder_files:
            logger.info("No indexed files found under target_folder=%s", target_folder)
            return []

    # 1. 问题向量化
    query_vectors = await get_embeddings([query])
    query_vec = query_vectors[0]

    # 2. 第一阶段：Qdrant 向量粗召回（默认捞 Top-15 子块）
    search_result = await d_repo.search_children(
        query_vector=query_vec,
        selected_files=selected_files,
        target_folder=target_folder,
        folder_files=folder_files,
        limit=candidate_k,
    )
    if not search_result:
        return []

    # 3. 提取唯一 parent_id 并回 MongoDB 批量拉取候选父块
    parent_ids = list(
        dict.fromkeys(
            hit.payload["parent_id"]
            for hit in search_result
            if hit.payload and "parent_id" in hit.payload
        )
    )
    parents_map = await d_repo.get_parents_by_ids(parent_ids)
    candidate_parents = [parents_map[pid] for pid in parent_ids if pid in parents_map]

    # 4. 第二阶段：Reranker 交叉编码器精排 + 低分噪音剔除
    ranked_parents = await rerank_parent_docs(
        query,
        candidate_parents,
        top_n=top_n_parents,
    )

    logger.info(
        "Retrieved %d children -> %d candidate parents -> %d after rerank (folder=%s, files=%d)",
        len(search_result),
        len(candidate_parents),
        len(ranked_parents),
        target_folder or "-",
        len(selected_files or []),
    )
    return ranked_parents


async def advanced_retrieve(
    query: str,
    *,
    selected_files: list[str] | None = None,
    target_folder: str | None = None,
    top_k_children: int | None = None,
    top_n_parents: int | None = None,
    doc_repo: DocumentRepository | None = None,
    file_repo: FileRepository | None = None,
) -> str:
    """线上 LangGraph 检索入口：返回拼接好来源标注的精排父块上下文文本。"""
    ranked_parents = await retrieve_ranked_parents(
        query,
        selected_files=selected_files,
        target_folder=target_folder,
        top_k_children=top_k_children,
        top_n_parents=top_n_parents,
        doc_repo=doc_repo,
        file_repo=file_repo,
    )
    if not ranked_parents:
        return ""

    contexts = [
        f"【来源笔记: {doc['source_file']}】\n{doc['full_context']}"
        for doc in ranked_parents
    ]
    return "\n\n---\n\n".join(contexts)

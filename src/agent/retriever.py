"""
三段式 Hybrid RAG 检索模块（src.agent.retriever）。

完整工业界标准 Hybrid RAG 流水线：
1. 范围解析：解析 selected_files 或递归匹配 target_folder 下的已索引文件；
2. 双路并行召回：
   - 语义向量路：Qdrant 粗召回 Top-15 子块 → 按序去重回捞 MongoDB 父块（理解同义概念）；
   - 关键词 BM25 路：在同范围父块上运行轻量 Okapi BM25（精准捕捉类名、缩写、快捷键、文件名）；
3. RRF 倒排秩融合：用 `1 / (60 + rank)` 合并两路候选并去重，取 Top-10 候选父块；
4. Cross-Encoder 终审精排：调用 `Qwen/Qwen3-Reranker-8B` 交叉打分，过滤低分噪音，输出最终 Top-4 父块。
"""
import asyncio
import logging
from typing import Any

from src.agent.bm25 import bm25_search_parents, reciprocal_rank_fusion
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


async def _vector_recall_parents(
    query: str,
    *,
    selected_files: list[str] | None,
    target_folder: str | None,
    folder_files: list[str] | None,
    candidate_k: int,
    doc_repo: DocumentRepository,
) -> list[dict[str, Any]]:
    """第一路（语义向量路）：Qdrant 搜子块 -> 去重回捞父块。"""
    query_vectors = await get_embeddings([query])
    query_vec = query_vectors[0]

    search_result = await doc_repo.search_children(
        query_vector=query_vec,
        selected_files=selected_files,
        target_folder=target_folder,
        folder_files=folder_files,
        limit=candidate_k,
    )
    if not search_result:
        return []

    parent_ids = list(
        dict.fromkeys(
            hit.payload["parent_id"]
            for hit in search_result
            if hit.payload and "parent_id" in hit.payload
        )
    )
    parents_map = await doc_repo.get_parents_by_ids(parent_ids)
    return [parents_map[pid] for pid in parent_ids if pid in parents_map]


async def _bm25_recall_parents(
    query: str,
    *,
    selected_files: list[str] | None,
    folder_files: list[str] | None,
    bm25_top_k: int,
    doc_repo: DocumentRepository,
) -> list[dict[str, Any]]:
    """第二路（关键词 BM25 路）：拉取范围内父块并在内存中执行毫秒级 Okapi BM25 排序。"""
    if not hasattr(doc_repo, "list_parents_in_scope"):
        return []
    scoped_parents = await doc_repo.list_parents_in_scope(
        selected_files=selected_files,
        folder_files=folder_files,
    )
    if not scoped_parents:
        return []
    return bm25_search_parents(query, scoped_parents, top_k=bm25_top_k)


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
    执行完整的「向量路 + BM25 路 → RRF 双路融合 → Reranker 精排过滤」，
    供线上问答与线下 RAGAS 评测 100% 同源复用。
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

    # 1. 并行发起「向量语义路」与「BM25 关键词路」（BM25 仅需几毫秒，不增加整体等待耗时）
    if settings.BM25_ENABLED:
        vector_parents, bm25_parents = await asyncio.gather(
            _vector_recall_parents(
                query,
                selected_files=selected_files,
                target_folder=target_folder,
                folder_files=folder_files,
                candidate_k=candidate_k,
                doc_repo=d_repo,
            ),
            _bm25_recall_parents(
                query,
                selected_files=selected_files,
                folder_files=folder_files,
                bm25_top_k=settings.BM25_TOP_K,
                doc_repo=d_repo,
            ),
        )
        candidate_parents = reciprocal_rank_fusion(
            [vector_parents, bm25_parents],
            top_k=settings.HYBRID_RRF_TOP_K,
        )
    else:
        vector_parents = await _vector_recall_parents(
            query,
            selected_files=selected_files,
            target_folder=target_folder,
            folder_files=folder_files,
            candidate_k=candidate_k,
            doc_repo=d_repo,
        )
        bm25_parents = []
        candidate_parents = vector_parents

    if not candidate_parents:
        return []

    # 2. 终审精排：Reranker 交叉编码器打分 + 低分噪音剔除
    ranked_parents = await rerank_parent_docs(
        query,
        candidate_parents,
        top_n=top_n_parents,
    )

    logger.info(
        "Hybrid retrieve: vec=%d, bm25=%d -> rrf=%d -> reranked=%d (folder=%s, files=%d)",
        len(vector_parents),
        len(bm25_parents),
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

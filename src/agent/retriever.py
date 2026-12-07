"""
两级父子检索模块（src.agent.retriever）：小块精准匹配（Qdrant）→ 大块回捞原文（MongoDB）。

【Phase 3 关键修复】：
- 之前学习模式虽然传了 target_folder，但检索函数完全忽略了它，实际变成了全库检索；
- 现在当选定 target_folder（且未选具体单文件）时，先通过 FileRepository 找出该文件夹及其子目录下
  所有已索引文件列表，再传给 Qdrant 做 source_file 过滤：
  1. 支持递归匹配子文件夹（选 "AI" 会同时包含 "AI/RAG.md" 和 "AI/Agent/LangGraph.md"）；
  2. 向下兼容旧向量数据——即使你还没重新全量扫库，按文件夹检索也能立刻 100% 生效！
"""
import logging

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


async def advanced_retrieve(
    query: str,
    *,
    selected_files: list[str] | None = None,
    target_folder: str | None = None,
    top_k_children: int = 5,
    doc_repo: DocumentRepository | None = None,
    file_repo: FileRepository | None = None,
) -> str:
    """执行两级父子检索，返回带来源标注的上下文文本（未命中返回空字符串）。"""
    d_repo = doc_repo or DocumentRepository()
    f_repo = file_repo or FileRepository()

    folder_files: list[str] | None = None
    if not selected_files and target_folder and target_folder.strip():
        folder_files = await _resolve_folder_files(target_folder, f_repo)
        if not folder_files:
            logger.info("No indexed files found under target_folder=%s", target_folder)
            return ""

    # 1. 问题向量化
    query_vectors = await get_embeddings([query])
    query_vec = query_vectors[0]

    # 2. Qdrant 子块向量检索（支持单文件或文件夹范围过滤）
    search_result = await d_repo.search_children(
        query_vector=query_vec,
        selected_files=selected_files,
        target_folder=target_folder,
        folder_files=folder_files,
        limit=top_k_children,
    )
    if not search_result:
        return ""

    # 3. 提取 parent_id 并保序去重
    parent_ids = list(
        dict.fromkeys(
            hit.payload["parent_id"]
            for hit in search_result
            if hit.payload and "parent_id" in hit.payload
        )
    )

    # 4. 回 MongoDB 批量拉取父块原文并拼接来源标注
    parents_map = await d_repo.get_parents_by_ids(parent_ids)
    contexts = [
        f"【来源笔记: {parents_map[pid]['source_file']}】\n{parents_map[pid]['full_context']}"
        for pid in parent_ids
        if pid in parents_map
    ]

    logger.info(
        "Retrieved %d children -> %d unique parents (folder=%s, files=%d)",
        len(search_result),
        len(contexts),
        target_folder or "-",
        len(selected_files or []),
    )
    return "\n\n---\n\n".join(contexts)

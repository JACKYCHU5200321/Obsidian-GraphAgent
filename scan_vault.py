"""
全量/增量建库与切块重建 CLI 脚本（scan_vault.py）。

用法：
1. 常规增量对齐（仅处理新增/修改文件 + 清理离线删除与新增 .ragignore 文件）：
    python scan_vault.py

2. 切块与向量快速重建（修改了 chunker.py 切块策略或 Embedding 模型后，重新切分父子块并更新 Qdrant，
   跳过耗时的三元组重新抽取，适合配合 RAGAS 调优检索指标）：
    python scan_vault.py --rechunk
"""
import argparse
import asyncio
import logging
from pathlib import Path

from qdrant_client.models import PointStruct

from src.core.config import get_settings
from src.core.database import db_manager
from src.core.logging import setup_logging
from src.ingestion.chunker import split_markdown_parent_child
from src.ingestion.loaders import ScannedPdfError, get_loader, is_supported_file
from src.ingestion.pipeline import delete_file_pipeline, get_embeddings, incremental_scan_vault
from src.ingestion.privacy import privacy_filter
from src.repositories.document_repo import DocumentRepository
from src.repositories.file_repo import FileRepository

logger = logging.getLogger("cogniduo.scanner")


async def rechunk_vault_vectors() -> None:
    """
    仅按最新 chunker.py 规则重新切分所有合规文件的父子块并更新 Qdrant 向量（保留已有三元组边），
    同时清理已删除或新加入 .ragignore 的目录数据。
    """
    settings = get_settings()
    vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
    file_repo = FileRepository(manager=db_manager)
    doc_repo = DocumentRepository(manager=db_manager)

    # 1. 先清理离线删除与新命中 .ragignore（如 copilot/）的旧数据
    cleaned = 0
    for rel_path in await file_repo.list_all_paths():
        if not (vault_path / rel_path).exists() or privacy_filter.is_path_ignored(rel_path):
            logger.info("🗑 Cleaning ignored/deleted file: %s", rel_path)
            await delete_file_pipeline(rel_path)
            cleaned += 1

    # 2. 对所有合规文件重新执行新切块器 + Embedding 更新
    rechunked = 0
    all_files = [p for p in vault_path.rglob("*") if p.is_file() and is_supported_file(p)]
    for file_path in all_files:
        rel_path = file_path.relative_to(vault_path).as_posix()
        if privacy_filter.is_path_ignored(rel_path):
            continue

        loader = get_loader(file_path)
        if loader is None:
            continue

        try:
            loaded = await loader.load(file_path)
        except ScannedPdfError:
            continue

        if privacy_filter.is_frontmatter_ignored(loaded.content):
            continue

        parents, children = split_markdown_parent_child(loaded.content, rel_path)
        if not parents:
            continue

        vectors = await get_embeddings([c["child_content"] for c in children])
        folder_str = str(Path(rel_path).parent).replace("\\", "/")
        points = [
            PointStruct(
                id=child["child_id"],
                vector=vec,
                payload={
                    "parent_id": child["parent_id"],
                    "source_file": child["source_file"],
                    "folder_path": folder_str,
                    "child_content": child["child_content"],
                    "has_image": False,
                },
            )
            for child, vec in zip(children, vectors, strict=True)
        ]
        await doc_repo.replace_file_chunks(rel_path, parents, points)
        rechunked += 1
        logger.info("↻ Re-chunked %s (%d parents, %d children)", rel_path, len(parents), len(children))

    logger.info("Rechunk complete: %d files updated, %d ignored/deleted files cleaned.", rechunked, cleaned)


async def run_cli(rechunk: bool) -> None:
    settings = get_settings()
    setup_logging(log_level=settings.LOG_LEVEL, log_dir=settings.log_path, log_filename="scanner.log")
    try:
        await db_manager.init_indexes()
        if rechunk:
            logger.info("🔧 Running fast re-chunk & vector update on: %s", settings.OBSIDIAN_VAULT_PATH)
            await rechunk_vault_vectors()
        else:
            logger.info("🔍 Starting incremental vault scan on: %s", settings.OBSIDIAN_VAULT_PATH)
            await incremental_scan_vault()
    finally:
        await db_manager.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="CogniDuo 知识库扫描与切块重建工具")
    parser.add_argument("--rechunk", action="store_true", help="按最新切块规则快速重建父子块与向量（保留已有图谱边）")
    cli_args = parser.parse_args()
    asyncio.run(run_cli(rechunk=cli_args.rechunk))

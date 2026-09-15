import asyncio
import logging
from pathlib import Path
from src.config import settings
from src.db import init_databases, file_registry
from src.privacy import privacy_filter
from src.pipeline import process_file_pipeline

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("vault_scanner")

async def full_vault_scan():
    vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
    if not vault_path.exists():
        raise FileNotFoundError(f"Vault path not found: {vault_path}")

    await init_databases()
    logger.info(f"🔍 Starting full vault scan on: {vault_path}")

    all_md_files = list(vault_path.rglob("*.md"))
    total = len(all_md_files)
    skipped_by_path = 0
    processed = 0

    for file_path in all_md_files:
        rel_path = file_path.relative_to(vault_path).as_posix()

        # 第一层：物理路径拦截
        if privacy_filter.is_path_ignored(rel_path):
            skipped_by_path += 1
            continue

        # 增量检查：对比 mtime，未修改且已 synced/ignored 的跳过
        stat = file_path.stat()
        existing_doc = await file_registry.find_one({"_id": rel_path})
        if existing_doc and existing_doc.get("last_modified") == stat.st_mtime:
            if existing_doc.get("sync_status") in ("synced", "ignored"):
                continue

        # 交付管道（内部包含第二层 Frontmatter 拦截）
        await process_file_pipeline(rel_path)
        processed += 1

    logger.info(
        f" Scan Complete! Total files: {total}, "
        f"Skipped by .ragignore: {skipped_by_path}, Processed: {processed}"
    )

if __name__ == "__main__":
    asyncio.run(full_vault_scan())
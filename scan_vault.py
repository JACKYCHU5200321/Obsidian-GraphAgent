"""
一次性全量/增量建库脚本（薄入口）。

适用场景：首次建库，或手动强制与本地 Obsidian 仓库做一次全量对齐。
用法：python scan_vault.py
"""
import asyncio
import logging

from src.core.config import get_settings
from src.core.database import db_manager
from src.core.logging import setup_logging
from src.ingestion.pipeline import incremental_scan_vault

logger = logging.getLogger("cogniduo.scanner")


async def full_vault_scan() -> None:
    settings = get_settings()
    setup_logging(log_level=settings.LOG_LEVEL, log_dir=settings.log_path, log_filename="scanner.log")
    try:
        await db_manager.init_indexes()
        logger.info("🔍 Starting vault scan on: %s", settings.OBSIDIAN_VAULT_PATH)
        await incremental_scan_vault()
    finally:
        await db_manager.close()


if __name__ == "__main__":
    asyncio.run(full_vault_scan())

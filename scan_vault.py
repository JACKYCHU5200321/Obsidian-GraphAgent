"""
一次性全量/增量建库脚本：手动触发时跑一遍增量扫描。

和 main.py 的区别：main.py 是常驻监听 + 启动扫描；本脚本是「手动执行一次扫描」，
适合首次建库，或想手动强制对齐一次时用。
"""
import asyncio
import logging
from src.config import settings
from src.db import init_databases
from src.pipeline import incremental_scan_vault

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("vault_scanner")

async def full_vault_scan():
    """全量/增量建库入口：初始化数据库后执行增量扫描。"""
    await init_databases()
    logger.info(f"🔍 Starting vault scan on: {settings.OBSIDIAN_VAULT_PATH}")
    await incremental_scan_vault()

if __name__ == "__main__":
    asyncio.run(full_vault_scan())

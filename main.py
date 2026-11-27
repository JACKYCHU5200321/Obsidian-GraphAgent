"""
Watchdog 常驻监听服务入口：监听 Obsidian vault 的文件变化并驱动入库。

启动流程：
1. 初始化数据库；
2. 创建 asyncio 队列 + 后台消费者 worker_loop；
3. 先启动 Watchdog 监听（从这一刻起捕获所有改动）；
4. 再跑一次增量扫描，补齐「离线期间」的改动 + 恢复崩溃残留的 processing 状态；
5. 进入常驻循环。

注意：先监听、后扫描的顺序是关键——这样扫描期间的新改动会被监听器捕获进队列，不会漏。
"""
import asyncio
import logging
from pathlib import Path
from watchdog.observers import Observer
from src.config import settings
from src.db import init_databases, file_registry
from src.watcher import DebouncedAsyncHandler
from src.pipeline import process_file_pipeline, delete_file_pipeline, handle_file_move, incremental_scan_vault

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("rag_agent")

async def worker_loop(queue: asyncio.Queue):
    """常驻后台消费事件队列：根据事件类型分发到对应的入库/删除/移动处理。"""
    while True:
        task = await queue.get()
        event_type = task["type"]

        if event_type in ("created", "modified"):
            # 新建/修改 → 先标记 pending，再走完整入库流水线
            rel_path = task["rel_path"]
            await file_registry.update_one(
                {"_id": rel_path},
                {"$set": {"sync_status": "pending"}},
                upsert=True
            )
            await process_file_pipeline(rel_path)
        elif event_type == "deleted":
            await delete_file_pipeline(task["rel_path"])
        elif event_type == "moved":
            await handle_file_move(task["old_rel_path"], task["new_rel_path"])

        queue.task_done()

async def main():
    vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
    if not vault_path.exists():
        raise FileNotFoundError(f"Vault path does not exist: {vault_path}")

    # 1. 确保集合/索引初始化
    await init_databases()

    # 2. 创建异步队列与消费者任务
    queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    worker_task = asyncio.create_task(worker_loop(queue))

    # 3. 启动 Watchdog 监听（先启动监听，再补历史，避免扫描期间改动被漏掉）
    event_handler = DebouncedAsyncHandler(queue, loop)
    observer = Observer()
    observer.schedule(event_handler, str(vault_path), recursive=True)
    observer.start()
    logger.info(f"🚀 Watchdog started. Watching Obsidian Vault at: {vault_path}")

    # 4. 启动时增量扫描：补齐「离线期间」的新增/修改 + 恢复残留的 processing 状态
    #    （此时监听器已在运行，扫描期间的新改动会被捕获进队列，不会丢）
    await incremental_scan_vault()

    # 5. 常驻循环，等待事件；Ctrl+C 触发取消
    try:
        while True:
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        pass
    finally:
        observer.stop()
        observer.join()
        worker_task.cancel()

if __name__ == "__main__":
    asyncio.run(main())

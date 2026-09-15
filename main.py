import asyncio
import logging
from pathlib import Path
from watchdog.observers import Observer
from src.config import settings
from src.db import init_databases, file_registry
from src.watcher import DebouncedAsyncHandler
from src.pipeline import process_file_pipeline, delete_file_pipeline, handle_file_move

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("rag_agent")

async def worker_loop(queue: asyncio.Queue):
    """常驻后台消费事件队列"""
    while True:
        task = await queue.get()
        event_type = task["type"]

        if event_type in ("created", "modified"):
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

    # 1. 确保集合初始化
    await init_databases()

    # 2. 创建异步队列与消费者任务
    queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    worker_task = asyncio.create_task(worker_loop(queue))

    # 3. 启动 Watchdog 监听
    event_handler = DebouncedAsyncHandler(queue, loop)
    observer = Observer()
    observer.schedule(event_handler, str(vault_path), recursive=True)
    observer.start()
    logger.info(f"🚀 Watchdog started. Watching Obsidian Vault at: {vault_path}")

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
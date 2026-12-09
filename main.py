"""
Watchdog 常驻监听服务入口（薄入口）。

启动流程：
1. 初始化统一日志（写入 E 盘 logs/worker.log）与数据库索引；
2. 创建带背压上限的 asyncio 队列（WATCHER_QUEUE_MAXSIZE）防止内存堆积；
3. 先启动 Watchdog 监听（真尾沿防抖），再跑一次增量扫描补齐离线改动；
4. 退出时优雅关闭 Watchdog、定时器与数据库连接池。
"""
import asyncio
import logging
from pathlib import Path

from watchdog.observers import Observer

from src.core.config import get_settings
from src.core.database import db_manager
from src.core.logging import setup_logging
from src.ingestion.pipeline import (
    delete_file_pipeline,
    handle_directory_delete,
    handle_directory_move,
    handle_file_move,
    incremental_scan_vault,
    process_file_pipeline,
)
from src.ingestion.watcher import DebouncedAsyncHandler
from src.repositories.file_repo import FileRepository

logger = logging.getLogger("cogniduo.worker")


async def worker_loop(queue: asyncio.Queue, file_repo: FileRepository) -> None:
    """后台消费者协程：按事件类型分发到入库 / 删除 / 移动流水线。"""
    while True:
        task = await queue.get()
        try:
            event_type = task["type"]
            if event_type in ("created", "modified"):
                rel_path = task["rel_path"]
                await file_repo.upsert_status(rel_path, {"sync_status": "pending"})
                await process_file_pipeline(rel_path)
            elif event_type == "deleted":
                await delete_file_pipeline(task["rel_path"])
            elif event_type == "moved":
                await handle_file_move(task["old_rel_path"], task["new_rel_path"])
            elif event_type == "dir_moved":
                await handle_directory_move(task["old_dir_rel_path"], task["new_dir_rel_path"])
            elif event_type == "dir_deleted":
                await handle_directory_delete(task["dir_rel_path"])
        except Exception as exc:
            logger.exception("Unhandled error in worker_loop for task %s: %s", task, exc)
        finally:
            queue.task_done()


async def main() -> None:
    settings = get_settings()
    setup_logging(log_level=settings.LOG_LEVEL, log_dir=settings.log_path, log_filename="worker.log")

    vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
    if not vault_path.exists():
        raise FileNotFoundError(f"Vault path does not exist: {vault_path}")

    await db_manager.init_indexes()

    queue: asyncio.Queue = asyncio.Queue(maxsize=settings.WATCHER_QUEUE_MAXSIZE)
    loop = asyncio.get_running_loop()
    file_repo = FileRepository(manager=db_manager)
    worker_task = asyncio.create_task(worker_loop(queue, file_repo))

    event_handler = DebouncedAsyncHandler(queue, loop, vault_path=vault_path)
    observer = Observer()
    observer.schedule(event_handler, str(vault_path), recursive=True)
    observer.start()
    logger.info("🚀 Watchdog started. Watching Obsidian Vault at: %s", vault_path)

    # 先监听、后扫描，确保扫描期间的新改动会被监听器捕获，不会遗漏
    await incremental_scan_vault()

    try:
        while True:
            await asyncio.sleep(1)
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    finally:
        event_handler.stop()
        observer.stop()
        observer.join()
        worker_task.cancel()
        await db_manager.close()
        logger.info("Watchdog worker stopped cleanly.")


if __name__ == "__main__":
    asyncio.run(main())

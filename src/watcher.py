import time
import asyncio
import logging
from pathlib import Path
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler, FileSystemEvent
from src.config import settings
from src.db import file_registry
from src.privacy import privacy_filter

logger = logging.getLogger(__name__)

class DebouncedAsyncHandler(FileSystemEventHandler):
    """将 Watchdog 线程事件桥接到 AsyncIO 队列，并附带 1 秒防抖"""
    def __init__(self, queue: asyncio.Queue, loop: asyncio.AbstractEventLoop, debounce_seconds: float = 1.0):
        super().__init__()
        self.queue = queue
        self.loop = loop
        self.debounce_seconds = debounce_seconds
        self.last_events: dict[str, float] = {}

    def _handle(self, event: FileSystemEvent, event_type: str):
        if event.is_directory:
            return
        src_path = Path(event.src_path)
        if src_path.suffix.lower() != ".md":
            return

        vault = Path(settings.OBSIDIAN_VAULT_PATH)
        try:
            rel_path = src_path.relative_to(vault).as_posix()
        except ValueError:
            return

        if privacy_filter.is_path_ignored(rel_path):
            # 命中黑名单直接丢弃，不加入队列，不产生多余读取
            return

        now = time.time()
        if event.src_path in self.last_events and (now - self.last_events[event.src_path]) < self.debounce_seconds:
            return
        self.last_events[event.src_path] = now

        self.loop.call_soon_threadsafe(
            self.queue.put_nowait,
            {"type": event_type, "rel_path": rel_path, "full_path": str(src_path)}
        )

    def on_created(self, event):
        self._handle(event, "created")

    def on_modified(self, event):
        self._handle(event, "modified")

    def on_deleted(self, event):
        self._handle(event, "deleted")

    def on_moved(self, event):
        if event.is_directory:
            return
        src_path = Path(event.src_path)
        dest_path = Path(event.dest_path)
        if dest_path.suffix.lower() != ".md":
            return

        vault = Path(settings.OBSIDIAN_VAULT_PATH)
        try:
            old_rel = src_path.relative_to(vault).as_posix()
            new_rel = dest_path.relative_to(vault).as_posix()
        except ValueError:
            return

        # 如果移入私密区，等价于删除
        old_ignored = privacy_filter.is_path_ignored(old_rel)
        new_ignored = privacy_filter.is_path_ignored(new_rel)

        if not old_ignored and new_ignored:
            self._handle(event, "deleted")
            return
        elif old_ignored and not new_ignored:
            self.loop.call_soon_threadsafe(
                self.queue.put_nowait,
                {"type": "created", "rel_path": new_rel, "full_path": str(dest_path)}
            )
            return
        elif old_ignored and new_ignored:
            return

        # 正常移动
        self.loop.call_soon_threadsafe(
            self.queue.put_nowait,
            {"type": "moved", "old_rel_path": old_rel, "new_rel_path": new_rel}
        )
"""
文件监听器：把 Watchdog 的线程事件桥接到 asyncio 队列，附带防抖。

职责：只负责「检测文件变化并投递事件」，不直接操作数据库（真正入库由 main.py 的 worker_loop 消费队列完成）。
"""
import time
import asyncio
import logging
from pathlib import Path
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler, FileSystemEvent
from src.config import settings
from src.privacy import privacy_filter

logger = logging.getLogger(__name__)

class DebouncedAsyncHandler(FileSystemEventHandler):
    """把 Watchdog 线程事件桥接到 AsyncIO 队列，并附带 1 秒防抖（避免一次保存触发多次事件）。"""
    def __init__(self, queue: asyncio.Queue, loop: asyncio.AbstractEventLoop, debounce_seconds: float = 1.0):
        super().__init__()
        self.queue = queue
        self.loop = loop
        self.debounce_seconds = debounce_seconds
        self.last_events: dict[str, float] = {}   # 记录每个文件最近一次事件时间，用于防抖

    def _handle(self, event: FileSystemEvent, event_type: str):
        """统一处理入口：过滤目录/非 md 文件，做隐私拦截和防抖后投递到队列。"""
        if event.is_directory:
            return
        src_path = Path(event.src_path)
        if src_path.suffix.lower() != ".md":
            return

        # 转成相对 vault 的路径（用 as_posix 统一成正斜杠）
        vault = Path(settings.OBSIDIAN_VAULT_PATH)
        try:
            rel_path = src_path.relative_to(vault).as_posix()
        except ValueError:
            return  # 不在 vault 内的事件直接忽略

        # 命中隐私黑名单直接丢弃，不进队列（不产生多余读取）
        if privacy_filter.is_path_ignored(rel_path):
            return

        # 防抖：同一文件在 debounce_seconds 内的重复事件只保留第一次
        now = time.time()
        if event.src_path in self.last_events and (now - self.last_events[event.src_path]) < self.debounce_seconds:
            return
        self.last_events[event.src_path] = now

        # 从 Watchdog 线程安全地投递到 asyncio 队列
        self.loop.call_soon_threadsafe(
            self.queue.put_nowait,
            {"type": event_type, "rel_path": rel_path, "full_path": str(src_path)}
        )

    # ---- Watchdog 事件回调 ----
    def on_created(self, event):
        self._handle(event, "created")

    def on_modified(self, event):
        self._handle(event, "modified")

    def on_deleted(self, event):
        self._handle(event, "deleted")

    def on_moved(self, event):
        """移动/重命名：需要额外判断「是否移入/移出隐私区」，不同情况语义不同。"""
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

        # 判断旧/新路径是否在隐私区，据此决定等价事件类型
        old_ignored = privacy_filter.is_path_ignored(old_rel)
        new_ignored = privacy_filter.is_path_ignored(new_rel)

        if not old_ignored and new_ignored:
            # 移入隐私区 → 等价于「删除」（清掉旧数据）
            self._handle(event, "deleted")
            return
        elif old_ignored and not new_ignored:
            # 从隐私区移出 → 等价于「新建」（重新入库）
            self.loop.call_soon_threadsafe(
                self.queue.put_nowait,
                {"type": "created", "rel_path": new_rel, "full_path": str(dest_path)}
            )
            return
        elif old_ignored and new_ignored:
            # 隐私区内部移动 → 忽略
            return

        # 正常移动：投递 moved 事件，走零 token 的指针更新
        self.loop.call_soon_threadsafe(
            self.queue.put_nowait,
            {"type": "moved", "old_rel_path": old_rel, "new_rel_path": new_rel}
        )

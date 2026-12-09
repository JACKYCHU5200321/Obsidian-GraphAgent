"""
文件监听器（src.ingestion.watcher）：把 Watchdog 线程事件桥接到 asyncio 队列。

【Phase 3 核心修复：从「节流 Throttle」升级为「真正的尾沿防抖 Debounce」】
- 旧版问题：收到第 1 次保存就立刻投递，然后把接下来 1 秒内的保存事件全部丢掉！
  结果你写笔记时连续按了两次 Ctrl+S，第 2 次最新修改可能直接丢失。
- 新版做法：为每个文件路径维护一个 threading.Timer；每次收到 created/modified 事件时，
  如果已有未触发的定时器就先取消再重新计时，直到你「停笔满 debounce_seconds」后，
  才把最新状态投递进 asyncio.Queue，既省 API 调用又绝不丢最后一次保存！
"""
import asyncio
import logging
import threading
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler

from src.core.config import get_settings
from src.ingestion.loaders import is_supported_file
from src.ingestion.privacy import PrivacyFilter, privacy_filter

logger = logging.getLogger(__name__)


class DebouncedAsyncHandler(FileSystemEventHandler):
    """带真正尾沿防抖的 Watchdog 异步事件处理器。"""

    def __init__(
        self,
        queue: asyncio.Queue,
        loop: asyncio.AbstractEventLoop,
        *,
        debounce_seconds: float = 1.0,
        vault_path: Path | None = None,
        privacy: PrivacyFilter = privacy_filter,
    ) -> None:
        super().__init__()
        self.queue = queue
        self.loop = loop
        self.debounce_seconds = debounce_seconds
        self._vault_path = vault_path or Path(get_settings().OBSIDIAN_VAULT_PATH)
        self._privacy = privacy

        # 线程安全锁 + 每个文件路径对应的待触发定时器
        self._lock = threading.Lock()
        self._timers: dict[str, threading.Timer] = {}

    def _to_rel_path(self, path: Path) -> str | None:
        """把绝对路径转为相对 vault 的 POSIX 路径；不在 vault 内返回 None。"""
        try:
            return path.relative_to(self._vault_path).as_posix()
        except ValueError:
            return None

    def _enqueue(self, payload: dict) -> None:
        """从 Watchdog 后台线程安全地把事件投递到 asyncio 队列（队列满时记录告警防崩溃）。"""

        def _safe_put() -> None:
            try:
                self.queue.put_nowait(payload)
            except asyncio.QueueFull:
                logger.warning("Watcher queue full, dropping event: %s", payload)

        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(_safe_put)

    def _cancel_timer(self, rel_path: str) -> None:
        """取消指定文件路径尚未触发的防抖定时器。"""
        with self._lock:
            timer = self._timers.pop(rel_path, None)
            if timer is not None:
                timer.cancel()

    def _cancel_timers_under_prefix(self, dir_rel_path: str) -> None:
        """当整个文件夹被移动或删除时，批量取消该文件夹下所有排队中的文件防抖定时器。"""
        prefix = dir_rel_path.strip("/") + "/"
        with self._lock:
            to_cancel = [k for k in self._timers if k.startswith(prefix)]
            for key in to_cancel:
                timer = self._timers.pop(key, None)
                if timer is not None:
                    timer.cancel()

    def _schedule_debounced(self, rel_path: str, payload: dict) -> None:
        """重置指定文件的尾沿防抖定时器：在停笔 debounce_seconds 后再投递。"""
        with self._lock:
            existing = self._timers.pop(rel_path, None)
            if existing is not None:
                existing.cancel()

            def _fire() -> None:
                with self._lock:
                    self._timers.pop(rel_path, None)
                self._enqueue(payload)

            timer = threading.Timer(self.debounce_seconds, _fire)
            timer.daemon = True
            self._timers[rel_path] = timer
            timer.start()

    def stop(self) -> None:
        """优雅关闭：取消所有尚未触发的防抖定时器，防止退出后残留后台线程。"""
        with self._lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()

    def _handle_write_event(self, event: FileSystemEvent, event_type: str) -> None:
        """统一处理 created / modified：过滤非支持文件与隐私路径，走尾沿防抖。"""
        if event.is_directory:
            return
        src_path = Path(event.src_path)
        if not is_supported_file(src_path):
            return

        rel_path = self._to_rel_path(src_path)
        if rel_path is None or self._privacy.is_path_ignored(rel_path):
            return

        self._schedule_debounced(
            rel_path,
            {"type": event_type, "rel_path": rel_path, "full_path": str(src_path)},
        )

    def on_created(self, event: FileSystemEvent) -> None:
        self._handle_write_event(event, "created")

    def on_modified(self, event: FileSystemEvent) -> None:
        self._handle_write_event(event, "modified")

    def on_deleted(self, event: FileSystemEvent) -> None:
        """删除事件无需防抖：支持单文件删除与整文件夹删除（Windows 删除目录只发一条目录事件）。"""
        src_path = Path(event.src_path)
        rel_path = self._to_rel_path(src_path)
        if rel_path is None or rel_path == ".":
            return

        if event.is_directory:
            self._cancel_timers_under_prefix(rel_path)
            self._enqueue({"type": "dir_deleted", "dir_rel_path": rel_path})
            return

        if not is_supported_file(src_path) or self._privacy.is_path_ignored(rel_path):
            return

        self._cancel_timer(rel_path)
        self._enqueue({"type": "deleted", "rel_path": rel_path, "full_path": str(src_path)})

    def on_moved(self, event: FileSystemEvent) -> None:
        """
        移动/重命名事件：
        - 整文件夹移动/重命名（含 Obsidian 删除文件夹移入 .trash/）→ 投递 dir_moved 批量处理；
        - 单文件移动/重命名 → 根据旧/新路径是否落入隐私区，转换成 delete / create / move 语义。
        """
        src_path = Path(event.src_path)
        dest_path = Path(event.dest_path)
        old_rel = self._to_rel_path(src_path)
        new_rel = self._to_rel_path(dest_path)
        if old_rel is None or new_rel is None:
            return

        if event.is_directory:
            self._cancel_timers_under_prefix(old_rel)
            self._enqueue(
                {
                    "type": "dir_moved",
                    "old_dir_rel_path": old_rel,
                    "new_dir_rel_path": new_rel,
                }
            )
            return

        if not is_supported_file(dest_path):
            return

        self._cancel_timer(old_rel)

        old_ignored = self._privacy.is_path_ignored(old_rel)
        new_ignored = self._privacy.is_path_ignored(new_rel)

        if not old_ignored and new_ignored:
            # 移入隐私区（如拖进 Private/ 或删除进 .trash/）→ 等价于删除旧索引
            self._enqueue({"type": "deleted", "rel_path": old_rel, "full_path": str(src_path)})
        elif old_ignored and not new_ignored:
            # 移出隐私区 → 等价于新建入库
            self._schedule_debounced(
                new_rel,
                {"type": "created", "rel_path": new_rel, "full_path": str(dest_path)},
            )
        elif not old_ignored and not new_ignored:
            # 正常移动 → 走零 Token 指针更新
            self._enqueue({"type": "moved", "old_rel_path": old_rel, "new_rel_path": new_rel})

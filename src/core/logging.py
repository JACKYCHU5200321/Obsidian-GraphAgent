"""
统一日志与请求追踪模块（src.core.logging）。

【为什么企业项目不能随便 print() 或到处写 logging.basicConfig()？】
1. 请求追踪（trace_id / request_id）：并发请求时日志会交错打印，给每条日志带上唯一 trace_id，
   就能一键过滤出「某一次提问」从路由 → 检索 → 模型调用 → 报错的完整链路；
2. 磁盘安全（日志轮转）：使用 RotatingFileHandler 限制单个日志文件最大 5MB、最多保留 3 份，
   且目录指向 E 盘 logs/，绝不会把磁盘写爆，也不会占用 C 盘；
3. 降噪：调高第三方底层库（如 httpx / pymongo / watchdog）的日志级别，只保留关键业务信息。
"""
import logging
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ContextVar 是 Python 异步协程安全的「上下文变量」：
# 每个并发请求（协程）都有自己独立的 request_id，互不串号。
request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    """日志过滤器：自动往每条日志记录里注入当前的 request_id 字段。"""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get()
        return True


def setup_logging(
    log_level: str = "INFO",
    log_dir: Path | None = None,
    log_filename: str = "cogniduo.log",
) -> logging.Logger:
    """
    初始化全局日志系统（幂等：重复调用不会叠加重复的 handler）。

    参数：
    - log_level: 日志级别（如 "INFO", "DEBUG"）
    - log_dir: 日志文件保存目录；传 None 时仅输出到控制台（单元测试常用）
    - log_filename: 日志文件名，默认 cogniduo.log
    """
    root_logger = logging.getLogger()
    level = getattr(logging, log_level.upper(), logging.INFO)
    root_logger.setLevel(level)

    # 先清理已有 handler，避免 uvicorn 热重载或重复初始化导致同一条日志打印两遍
    if root_logger.handlers:
        root_logger.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] [req=%(request_id)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    req_filter = RequestIdFilter()

    # 1. 控制台输出（开发调试时实时查看）
    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(req_filter)
    root_logger.addHandler(console_handler)

    # 2. 文件滚动输出（落盘到 E 盘 logs/，单文件上限 5MB，最多保留 3 个备份 = 最多占 20MB）
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            filename=log_dir / log_filename,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(req_filter)
        root_logger.addHandler(file_handler)

    # 3. 压低第三方网络/驱动库的冗余日志，让控制台聚焦在 CogniDuo 自身业务上
    for noisy_logger in ("httpx", "httpcore", "pymongo", "urllib3", "watchdog"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)

    return logging.getLogger("cogniduo")

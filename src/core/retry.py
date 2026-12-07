"""
通用异步重试工具（src.core.retry）。

【相比旧版 src/retry.py 的工程化升级】：
- 支持指定 retryable_exceptions（只对网络抖动/超时/临时错误重试），
  避免对「参数写错（ValueError）」「类型错误（TypeError）」这种重试 100 次也不可能成功的错误白白等待；
- 保留指数退避（base_delay * 2^n）+ 随机抖动（jitter），防止并发任务同时重试造成「惊群效应」打爆 API。
"""
import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from typing import TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def retry_async(
    func: Callable[..., Awaitable[T]],
    *args,
    max_retries: int = 3,
    base_delay: float = 1.0,
    retryable_exceptions: tuple[type[BaseException], ...] = (Exception,),
    **kwargs,
) -> T:
    """
    重试一个异步可调用对象 func(*args, **kwargs)。

    参数说明：
    - max_retries: 总尝试次数（含首次调用，例如 3 表示最多执行 3 次、重试 2 次）
    - base_delay: 基础退避秒数（第 1 次失败等 ~1s，第 2 次等 ~2s，依此类推）
    - retryable_exceptions: 允许触发重试的异常类型元组；不在此元组内的异常会立刻抛出
    """
    if max_retries < 1:
        raise ValueError("max_retries must be >= 1")

    for attempt in range(max_retries):
        try:
            return await func(*args, **kwargs)
        except retryable_exceptions as exc:
            # 最后一次尝试仍失败，不再等待，直接把异常抛给上层处理
            if attempt == max_retries - 1:
                raise
            delay = base_delay * (2**attempt) + random.uniform(0, 0.5)
            logger.warning(
                "Transient error (%s), retry %d/%d in %.2fs: %s",
                type(exc).__name__,
                attempt + 1,
                max_retries - 1,
                delay,
                exc,
            )
            await asyncio.sleep(delay)

    # 理论上不会执行到这里，仅满足静态类型检查器的穷尽性要求
    raise RuntimeError("retry_async exhausted unexpectedly")

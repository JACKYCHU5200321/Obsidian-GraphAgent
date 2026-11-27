"""
通用重试工具：给外部 LLM 调用加「重试 + 指数退避 + 随机抖动」。

背景：embedding / 三元组抽取 / 图片解析都走外部 API，网络抖动、限流、5xx、超时是常见瞬态错误。
若不加重试，一次抖动就可能让整篇文件入库失败（尤其 embedding 是硬失败，会让文件「暂时丢失」）。
"""
import asyncio
import logging
import random

logger = logging.getLogger(__name__)

async def retry_async(func, *args, max_retries: int = 3, base_delay: float = 1.0, **kwargs):
    """重试一个「返回 awaitable 的可调用对象」func(*args, **kwargs)。

    - 退避间隔：base_delay * 2^n（约 1s → 2s → 4s）+ 随机抖动，避免多个任务同时重试再次打爆 API；
    - 重试耗尽后仍失败则抛出异常，交给上层处理（如把文件标记 error）。
    """
    for attempt in range(max_retries):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            if attempt == max_retries - 1:
                raise  # 最后一次也失败，不再重试
            delay = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
            logger.warning(f"Transient error, retry {attempt + 1}/{max_retries - 1} in {delay:.1f}s: {e}")
            await asyncio.sleep(delay)

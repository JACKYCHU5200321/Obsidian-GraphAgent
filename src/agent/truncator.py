"""
Token 安全截断模块（src.agent.truncator）。

作用：在把检索到的本地笔记或图谱简报喂给大模型前执行词元上限截断，防止上下文爆炸。
存储约束：懒加载 tiktoken 编码器前先触发 config.ensure_local_dirs_and_env()，
确保编码词表下载到 E 盘 .cache/tiktoken，绝不写入 C 盘 Temp 目录。
"""
import logging
from functools import lru_cache

import tiktoken

from src.core.config import get_settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_encoder():
    """懒加载 cl100k_base 编码器；若环境不可用返回 None 并回退到字符估算。"""
    try:
        # 若有完整配置则先确保 TIKTOKEN_CACHE_DIR 指向 E 盘
        try:
            get_settings().ensure_local_dirs_and_env()
        except Exception:
            pass
        return tiktoken.get_encoding("cl100k_base")
    except Exception as exc:
        logger.warning("tiktoken encoder unavailable, falling back to char truncation: %s", exc)
        return None


def truncate_to_max_tokens(text: str, max_tokens: int = 24000) -> str:
    """若文本词元超出上限，截断尾部并追加警示标注；未超限则原样返回。"""
    if not text:
        return ""

    encoder = _get_encoder()
    if encoder is None:
        if len(text) <= max_tokens * 2:
            return text
        return text[: max_tokens * 2] + "\n\n...[⚠️ 内容过长，已由系统执行安全截断]..."

    tokens = encoder.encode(text)
    if len(tokens) <= max_tokens:
        return text

    logger.warning("Context exceeded %d tokens (was %d), truncating...", max_tokens, len(tokens))
    truncated_tokens = tokens[:max_tokens]
    return encoder.decode(truncated_tokens) + "\n\n...[⚠️ 内容过长，已由系统执行硬件级安全截断]..."

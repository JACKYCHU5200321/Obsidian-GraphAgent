import tiktoken
import logging
from typing import List
from langchain_core.messages import BaseMessage, trim_messages

logger = logging.getLogger(__name__)

try:
    # 使用通用 cl100k_base 编码器估算词元
    encoder = tiktoken.get_encoding("cl100k_base")
except Exception:
    encoder = None

def truncate_to_max_tokens(text: str, max_tokens: int = 24000) -> str:
    """若文本词元超出上限，执行尾部截断并追加警示标注"""
    if not text:
        return ""
    if not encoder:
        # 备用方案：按字符粗略截断 (1 token ≈ 2~3 字符)
        return text[: max_tokens * 2]

    tokens = encoder.encode(text)
    if len(tokens) <= max_tokens:
        return text

    logger.warning(f"Context exceeded {max_tokens} tokens (was {len(tokens)}), truncating...")
    truncated_tokens = tokens[:max_tokens]
    return encoder.decode(truncated_tokens) + "\n\n...[⚠️ 内容过长，已由系统执行硬件级安全截断]..."
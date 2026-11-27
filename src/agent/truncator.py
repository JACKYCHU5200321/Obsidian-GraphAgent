"""
Token 安全截断：把过长文本截断到指定词元上限，防止上下文过载 / OOM。

用在把检索到的本地笔记、图谱简报喂给 LLM 之前，做一道「硬性安全闸」。
"""
import tiktoken
import logging

logger = logging.getLogger(__name__)

try:
    # 用通用 cl100k_base 编码器估算词元（GPT 系模型通用，误差可接受）
    encoder = tiktoken.get_encoding("cl100k_base")
except Exception:
    encoder = None  # 编码器不可用时走字符粗略截断的备用方案

def truncate_to_max_tokens(text: str, max_tokens: int = 24000) -> str:
    """若文本词元超出上限，执行尾部截断并追加警示标注；未超限则原样返回。"""
    if not text:
        return ""
    if not encoder:
        # 备用方案：没有编码器时按字符粗略估算（1 token ≈ 2~3 字符）
        return text[: max_tokens * 2]

    tokens = encoder.encode(text)
    if len(tokens) <= max_tokens:
        return text

    # 超限：截断到 max_tokens，并追加明显的警示标注，提醒「内容被截断过」
    logger.warning(f"Context exceeded {max_tokens} tokens (was {len(tokens)}), truncating...")
    truncated_tokens = tokens[:max_tokens]
    return encoder.decode(truncated_tokens) + "\n\n...[⚠️ 内容过长，已由系统执行硬件级安全截断]..."

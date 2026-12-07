"""
图片多模态解析模块（src.ingestion.vision）。

作用：扫描笔记中的图片引用，调用 Qwen-VL-Max 转成文字描述后，仅在内存中以 blockquote 形式
注入正文（绝不修改你的原始 Obsidian 笔记文件），让图片内容也能被语义检索到。
"""
import asyncio
import base64
import logging
import re
from pathlib import Path

import dashscope
from dashscope import MultiModalConversation

from src.agent.prompts import VISION_DESCRIBE_PROMPT
from src.core.config import get_settings
from src.core.retry import retry_async

logger = logging.getLogger(__name__)

# 支持两种 Obsidian 图片引用语法：Wiki 双链 ![[xxx.png]] 与标准 Markdown ![](xxx.png)
WIKI_IMG_PATTERN = re.compile(r"!\[\[(.*?\.(?:png|jpg|jpeg))\]\]", re.IGNORECASE)
STD_IMG_PATTERN = re.compile(r"!\[.*?\]\((.*?\.(?:png|jpg|jpeg))\)", re.IGNORECASE)


def find_image_file(vault_path: Path, current_file_path: Path, img_filename: str) -> Path | None:
    """多策略定位图片文件：优先查找笔记同级目录，未命中则全仓库按文件名兜底匹配。"""
    local_candidate = current_file_path.parent / img_filename
    if local_candidate.exists() and local_candidate.is_file():
        return local_candidate

    for match in vault_path.rglob(img_filename):
        if match.is_file():
            return match
    return None


async def describe_image_with_qwen(image_path: Path) -> str | None:
    """异步调用 Qwen-VL-Max 解析单张图片；重试耗尽仍失败时返回 None（供上层标记 partial）。"""
    settings = get_settings()
    dashscope.api_key = settings.DASHSCOPE_API_KEY
    dashscope.base_http_api_url = settings.DASHSCOPE_BASE_HTTP_API_URL

    def _call_qwen() -> str:
        with open(image_path, "rb") as f:
            b64_img = base64.b64encode(f.read()).decode("utf-8")
        mime_type = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
        data_uri = f"data:{mime_type};base64,{b64_img}"

        messages = [
            {
                "role": "user",
                "content": [
                    {"image": data_uri},
                    {"text": VISION_DESCRIBE_PROMPT},
                ],
            }
        ]
        response = MultiModalConversation.call(
            model=settings.VISION_MODEL,
            messages=messages,
            api_key=settings.DASHSCOPE_API_KEY,
        )
        if response.status_code != 200:
            raise RuntimeError(f"DashScope Qwen-VL Error: <{response.code}> {response.message}")
        return response.output.choices[0].message.content[0]["text"]

    try:
        return await retry_async(lambda: asyncio.to_thread(_call_qwen))
    except Exception as exc:
        logger.error("Failed to describe image via Qwen-VL after retries (%s): %s", image_path.name, exc)
        return None


async def hydrate_markdown_images(
    content: str,
    file_path: Path,
    vault_path: Path,
) -> tuple[str, bool, bool]:
    """
    扫描 Markdown 正文中的图片引用，将 AI 描述注入正文（纯内存操作）。

    返回：(注入后的文本, 是否包含图片, 是否有图片解析失败)
    """
    has_image = False
    vision_failed = False
    img_matches: list[tuple[str, str]] = []

    for m in WIKI_IMG_PATTERN.finditer(content):
        img_matches.append((m.group(0), m.group(1)))
    for m in STD_IMG_PATTERN.finditer(content):
        img_matches.append((m.group(0), m.group(1)))

    if not img_matches:
        return content, False, False

    new_content = content
    for raw_tag, img_name in img_matches:
        target_file = find_image_file(vault_path, file_path, img_name.strip())
        if target_file:
            has_image = True
            logger.info("Processing image via Qwen-VL: %s", target_file.name)
            desc = await describe_image_with_qwen(target_file)
            if desc:
                injection = f"\n> **[AI图片解析]**: {desc}\n"
                new_content = new_content.replace(raw_tag, f"{raw_tag}{injection}")
            else:
                vision_failed = True

    return new_content, has_image, vision_failed

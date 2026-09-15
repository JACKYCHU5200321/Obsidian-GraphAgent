import re
import os
import base64
import asyncio
import logging
import dashscope
from dashscope import MultiModalConversation
from pathlib import Path
from src.config import settings

logger = logging.getLogger(__name__)
dashscope.api_key = settings.DASHSCOPE_API_KEY
dashscope.base_http_api_url = settings.DASHSCOPE_BASE_HTTP_API_URL

# 正则：语法 1 (Wiki Link) 与 语法 2 (Standard Markdown)
WIKI_IMG_PATTERN = re.compile(r'!\[\[(.*?\.(?:png|jpg|jpeg))\]\]', re.IGNORECASE)
STD_IMG_PATTERN = re.compile(r'!\[.*?\]\((.*?\.(?:png|jpg|jpeg))\)', re.IGNORECASE)

def find_image_file(vault_path: Path, current_file_path: Path, img_filename: str) -> Path | None:
    """多策略定位 Obsidian 内部图片路径"""
    # 1. 检查当前同级目录
    p = current_file_path.parent / img_filename
    if p.exists():
        return p
    # 2. 全 Vault 递归匹配文件名
    for match in vault_path.rglob(img_filename):
        if match.is_file():
            return match
    return None

async def describe_image_with_qwen(image_path: Path) -> str:
    """异步调用 Qwen-VL-Max 解析图片"""
    def _call_qwen():
        with open(image_path, "rb") as f:
            b64_img = base64.b64encode(f.read()).decode("utf-8")
        mime_type = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
        data_uri = f"data:{mime_type};base64,{b64_img}"

        messages = [
            {
                "role": "user",
                "content": [
                    {"image": data_uri},
                    {"text": "请详细描述这张图片的核心内容。如果是流程图、架构图，请明确列出各个节点和流转关系；如果是带有公式或代码的截图，请将其转译为纯文本描述。无需多余的客套话。"}
                ]
            }
        ]
        response = MultiModalConversation.call(model=settings.VISION_MODEL, messages=messages, api_key=settings.DASHSCOPE_API_KEY)
        if response.status_code == 200:
            return response.output.choices[0].message.content[0]["text"]
        else:
            logger.error(f"DashScope Qwen-VL Error: {response.code} - {response.message}")
            return ""

    return await asyncio.to_thread(_call_qwen)

async def hydrate_markdown_images(content: str, file_path: Path, vault_path: Path) -> tuple[str, bool]:
    """扫描并追加 AI 解析内容到内存中的 Markdown"""
    has_image = False
    img_matches = []

    for m in WIKI_IMG_PATTERN.finditer(content):
        img_matches.append((m.group(0), m.group(1)))
    for m in STD_IMG_PATTERN.finditer(content):
        img_matches.append((m.group(0), m.group(1)))

    if not img_matches:
        return content, False

    new_content = content
    for raw_tag, img_name in img_matches:
        target_file = find_image_file(vault_path, file_path, img_name.strip())
        if target_file:
            has_image = True
            logger.info(f"Processing image via Qwen-VL: {target_file.name}")
            desc = await describe_image_with_qwen(target_file)
            if desc:
                injection = f"\n> **[AI图片解析]**: {desc}\n"
                # 在图片语法下方注入 blockquote
                new_content = new_content.replace(raw_tag, f"{raw_tag}{injection}")

    return new_content, has_image
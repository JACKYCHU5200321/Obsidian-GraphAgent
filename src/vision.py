"""
图片多模态解析：把笔记里引用的图片转成 AI 文字描述，注入内存中的 Markdown 正文。

作用：图片本身不进向量库，但它的「文字描述」会被拼进笔记内容一起切块、向量化，
这样用户提问时能「搜到」图片相关的语义（例如架构图的节点和流转关系）。
"""
import re
import base64
import asyncio
import logging
import dashscope
from dashscope import MultiModalConversation
from pathlib import Path
from src.config import settings
from src.retry import retry_async

logger = logging.getLogger(__name__)
dashscope.api_key = settings.DASHSCOPE_API_KEY
dashscope.base_http_api_url = settings.DASHSCOPE_BASE_HTTP_API_URL

# 两种 Obsidian 图片引用语法：Wiki 链接 ![[xxx.png]] 和标准 Markdown ![](xxx.png)
WIKI_IMG_PATTERN = re.compile(r'!\[\[(.*?\.(?:png|jpg|jpeg))\]\]', re.IGNORECASE)
STD_IMG_PATTERN = re.compile(r'!\[.*?\]\((.*?\.(?:png|jpg|jpeg))\)', re.IGNORECASE)

def find_image_file(vault_path: Path, current_file_path: Path, img_filename: str) -> Path | None:
    """多策略定位图片文件：先查笔记同级目录，再全 vault 递归按文件名匹配。"""
    # 1. 优先查当前笔记同目录（Obsidian 最常见的图片存放方式）
    p = current_file_path.parent / img_filename
    if p.exists():
        return p
    # 2. 兜底：全 vault 递归按文件名匹配
    for match in vault_path.rglob(img_filename):
        if match.is_file():
            return match
    return None

async def describe_image_with_qwen(image_path: Path) -> str | None:
    """异步调用 Qwen-VL-Max 解析图片，返回文字描述；重试耗尽仍失败则返回 None。"""
    def _call_qwen():
        # 内部不再吞异常：失败直接抛出，交给外层 retry_async 重试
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
        if response.status_code != 200:
            raise RuntimeError(f"DashScope Qwen-VL Error: <{response.code}> {response.message}")
        return response.output.choices[0].message.content[0]["text"]

    try:
        # 重试包裹：外部调用抖动时自动重试（MultiModalConversation 是同步阻塞 API，丢线程池执行）
        return await retry_async(lambda: asyncio.to_thread(_call_qwen))
    except Exception as e:
        # 重试耗尽仍失败：返回 None 表示「失败」，让上层标记 partial 以便下次补回
        logger.error(f"Failed to describe image via Qwen-VL (after retries): {e}")
        return None

async def hydrate_markdown_images(content: str, file_path: Path, vault_path: Path) -> tuple[str, bool, bool]:
    """扫描笔记里的图片引用，把 AI 描述作为 blockquote 注入正文（只改内存，不写回原文件）。

    返回 (注入后的内容, 是否含图片, 是否有图片解析失败)。
    """
    has_image = False
    vision_failed = False
    img_matches = []

    # 收集两种语法的图片引用（原始标签 + 文件名）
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
            logger.info(f"Processing image via Qwen-VL: {target_file.name}")
            desc = await describe_image_with_qwen(target_file)
            if desc:
                injection = f"\n> **[AI图片解析]**: {desc}\n"
                # 在图片语法正下方注入 blockquote 描述
                new_content = new_content.replace(raw_tag, f"{raw_tag}{injection}")
            else:
                vision_failed = True  # 有图但解析失败

    return new_content, has_image, vision_failed

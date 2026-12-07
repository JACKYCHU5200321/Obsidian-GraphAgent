"""
Markdown 文档加载器（src.ingestion.loaders.markdown_loader）。
"""
from pathlib import Path

import aiofiles

from src.ingestion.loaders.base import BaseDocumentLoader, LoadedDocument


class MarkdownLoader(BaseDocumentLoader):
    """异步读取 UTF-8 Markdown 笔记文件。"""

    supported_extensions = (".md",)

    async def load(self, file_path: Path) -> LoadedDocument:
        async with aiofiles.open(file_path, encoding="utf-8", errors="ignore") as f:
            raw_text = await f.read()
        return LoadedDocument(content=raw_text)

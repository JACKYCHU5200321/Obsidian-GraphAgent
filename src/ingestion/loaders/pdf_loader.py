"""
PDF 文档加载器（src.ingestion.loaders.pdf_loader）。

【扩展点说明（为后续「读取 PDF + PDF 内嵌图片」预留）】：
- 当前版本使用 pymupdf4llm 将 PDF 转为保留标题与表格结构的 Markdown 文本；
- 若抽出的有效文本少于 MIN_TEXT_LENGTH（50 字），抛出 ScannedPdfError（疑似扫描件），
  避免把空白内容静默入库；
- 未来需要支持「PDF 内嵌图片解析」时，只需在本类里把图片临时解压到 E 盘 `settings.cache_path / "tmp"`，
  填入 `LoadedDocument.extracted_image_paths`，交给 `vision.py` 解析后在 `finally` 中自动清理，
  完全不用改动主入库流水线！
"""
import asyncio
from pathlib import Path

from src.ingestion.loaders.base import BaseDocumentLoader, LoadedDocument

MIN_PDF_TEXT_LENGTH = 50


class ScannedPdfError(ValueError):
    """当 PDF 抽取出的文本过少（疑似纯图片扫描件）时抛出。"""


class PdfLoader(BaseDocumentLoader):
    """用 pymupdf4llm 在线程池中将 PDF 转为 Markdown，避免阻塞 asyncio 事件循环。"""

    supported_extensions = (".pdf",)

    async def load(self, file_path: Path) -> LoadedDocument:
        def _extract_markdown() -> str:
            # 延迟导入：只有真正遇到 PDF 时才加载 pymupdf4llm，降低平时内存占用
            import pymupdf4llm

            return pymupdf4llm.to_markdown(str(file_path))

        markdown_text = await asyncio.to_thread(_extract_markdown)

        if len(markdown_text.strip()) < MIN_PDF_TEXT_LENGTH:
            raise ScannedPdfError(
                f"PDF 可抽取文本过少（<{MIN_PDF_TEXT_LENGTH} 字符，可能是扫描件）: {file_path.name}"
            )

        return LoadedDocument(content=markdown_text)

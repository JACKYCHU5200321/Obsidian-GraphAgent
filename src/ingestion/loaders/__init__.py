"""
文档加载器注册表（src.ingestion.loaders）。

对外提供两个极简辅助函数：
- is_supported_file(path) : 判断文件后缀是否在支持列表内（.md / .pdf）
- get_loader(path)        : 根据文件后缀返回对应的加载器实例
"""
from pathlib import Path

from src.ingestion.loaders.base import BaseDocumentLoader, LoadedDocument
from src.ingestion.loaders.markdown_loader import MarkdownLoader
from src.ingestion.loaders.pdf_loader import PdfLoader, ScannedPdfError

# 注册所有可用加载器：后续扩展新格式（如 .txt / .docx）只需往这里追加
_LOADERS: list[BaseDocumentLoader] = [
    MarkdownLoader(),
    PdfLoader(),
]

_LOADER_BY_EXT: dict[str, BaseDocumentLoader] = {
    ext: loader
    for loader in _LOADERS
    for ext in loader.supported_extensions
}

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(_LOADER_BY_EXT.keys())


def is_supported_file(path: Path) -> bool:
    """判断路径后缀是否为系统支持摄入的文档格式。"""
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def get_loader(path: Path) -> BaseDocumentLoader | None:
    """根据文件后缀获取对应的加载器；不支持的格式返回 None。"""
    return _LOADER_BY_EXT.get(path.suffix.lower())


__all__ = [
    "BaseDocumentLoader",
    "LoadedDocument",
    "MarkdownLoader",
    "PdfLoader",
    "ScannedPdfError",
    "SUPPORTED_EXTENSIONS",
    "is_supported_file",
    "get_loader",
]

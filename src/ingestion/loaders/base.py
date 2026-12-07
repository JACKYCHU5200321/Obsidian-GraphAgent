"""
文档加载器基类与统一产出结构（src.ingestion.loaders.base）。

【为什么要抽出 Loader 抽象层（策略模式）？】
原本 pipeline.py 里用 if suffix == ".md" ... else ... 硬编码判断文件类型；
以后你要加「提取 PDF 里的图片」「解析 Word / HTML / 代码文件」时，如果全塞在 pipeline.py 里，
流水线会变得越来越臃肿。
抽出 BaseDocumentLoader 后，新增一种文件类型只需新增一个 Loader 类并注册，不动流水线主干！
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class LoadedDocument:
    """加载器输出的标准化文档结构，供后续隐私检查、视觉解析与父子切块统一消费。"""

    content: str
    """提取后的 Markdown 文本内容。"""

    has_embedded_images: bool = False
    """文档中是否包含已提取的内嵌图片（预留给后续 PDF 图片解析功能）。"""

    extracted_image_paths: list[Path] = field(default_factory=list)
    """若加载器从 PDF 等二进制文档中临时提取出了图片，记录其 E 盘临时路径，用完由流水线统一清理。"""


class BaseDocumentLoader(ABC):
    """所有文档加载器的抽象基类。"""

    supported_extensions: tuple[str, ...] = ()

    @abstractmethod
    async def load(self, file_path: Path) -> LoadedDocument:
        """异步读取指定文件并返回标准化的 LoadedDocument。"""

"""
知识三元组抽取模块（src.ingestion.extractor）。

作用：调用 Qwen OpenAI 兼容接口（function calling 结构化输出），从笔记父块中抽取
「源实体 → 关系 → 目标实体」三元组，写入 MongoDB 的 knowledge_edges 供 GraphRAG 拓扑分析。
"""
import logging
from functools import lru_cache

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from src.agent.prompts import TRIPLET_EXTRACTION_PROMPT
from src.core.config import get_settings
from src.core.retry import retry_async

logger = logging.getLogger(__name__)


class Triplet(BaseModel):
    """单条知识三元组：实体 A → 关系 → 实体 B。"""

    source: str = Field(description="源实体（简短名词或术语）")
    relation: str = Field(description="关系（简明动宾结构）")
    target: str = Field(description="目标实体（简短名词或术语）")


class TripletList(BaseModel):
    """单次抽取返回的三元组集合。"""

    triplets: list[Triplet] = Field(description="抽取出的所有三元组")


@lru_cache(maxsize=1)
def _get_structured_extractor():
    """延迟创建结构化抽取器，支持通过 EXTRACTION_BASE_URL / EXTRACTION_API_KEY 切换任意 OpenAI 兼容模型。"""
    settings = get_settings()
    api_key = settings.EXTRACTION_API_KEY.strip() or settings.DASHSCOPE_API_KEY
    base_url = settings.EXTRACTION_BASE_URL.strip() or settings.QWEN_BASE_URL
    llm = ChatOpenAI(
        model=settings.EXTRACTION_MODEL,
        openai_api_key=api_key,
        openai_api_base=base_url,
        temperature=0,
    )
    return llm.with_structured_output(TripletList, method="function_calling")


async def extract_triplets_with_qwen(text: str) -> list[dict[str, str]] | None:
    """
    异步抽取文本中的知识三元组。

    返回值区分两种语义：
    - 返回 []   : 抽取成功，但片段中无实质技术概念；
    - 返回 None : 重试耗尽仍失败，上层据此把文件标记为 partial 以便下次补齐。
    """
    if len(text.strip()) < 40:
        return []

    extractor = _get_structured_extractor()
    try:
        result = await retry_async(
            lambda: extractor.ainvoke(
                [
                    SystemMessage(content=TRIPLET_EXTRACTION_PROMPT),
                    HumanMessage(content=f"笔记内容片段：\n{text[:2000]}"),
                ]
            )
        )
        return [t.model_dump() for t in result.triplets]
    except Exception as exc:
        logger.warning("Failed to extract triplets via Qwen after retries: %s", exc)
        return None

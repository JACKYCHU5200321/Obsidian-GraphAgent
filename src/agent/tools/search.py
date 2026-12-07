"""
联网搜索工具（src.agent.tools.search）：封装 Tavily 供学习模式 LLM 自主调用。
"""
import logging

from langchain_core.tools import tool
from tavily import TavilyClient

from src.core.config import get_settings

logger = logging.getLogger(__name__)


@tool
def web_search(query: str) -> str:
    """当本地笔记不足以回答、或用户要求联网/最新/来源信息时，搜索网页补充资料。
    query 是用于搜索引擎的精炼关键词短语。"""
    settings = get_settings()
    if not settings.TAVILY_API_KEY:
        return "⚠️ 未配置 TAVILY_API_KEY，联网搜索暂不可用。请告知用户可在 .env 中配置后启用。"

    try:
        client = TavilyClient(api_key=settings.TAVILY_API_KEY)
        response = client.search(query=query, max_results=4, search_depth="basic")
    except Exception as exc:
        logger.error("Tavily search error: %s", exc)
        return "⚠️ 搜索服务暂时不可用，请告知用户稍后重试或改用官方来源。"

    results = response.get("results", [])
    if not results:
        return "未找到相关结果。"

    return "\n\n".join(
        f"标题: {r.get('title')}\n内容: {r.get('content')}\n链接: {r.get('url')}"
        for r in results
    )

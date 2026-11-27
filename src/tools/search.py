"""
联网搜索工具：用 Tavily 搜索网页，暴露成 LangChain @tool 供 LLM 自主调用。

docstring 就是模型判断「何时该调这个工具」的依据；返回明确的结果/错误文本，
模型据此决定是否继续、以及怎么跟用户解释（失败时不会傻乎乎反复换词重试）。
"""
import logging
from langchain_core.tools import tool
from tavily import TavilyClient
from src.config import settings

logger = logging.getLogger(__name__)

@tool
def web_search(query: str) -> str:
    """当本地笔记不足以回答、或用户要求联网/最新/来源信息时，搜索网页补充资料。
    query 是用于搜索引擎的精炼关键词短语。"""
    try:
        client = TavilyClient(api_key=settings.TAVILY_API_KEY)
        # search_depth="basic"：快速便宜；max_results=4：控制返回量，避免上下文过载
        response = client.search(query=query, max_results=4, search_depth="basic")
    except Exception as e:
        # 失败返回明确的错误信息（而不是空串），让模型知道「是服务挂了」而不是「没搜到」，
        # 从而直接告知用户，而不是反复换关键词空转重试。
        logger.error(f"Tavily search error: {e}")
        return "⚠️ 搜索服务暂时不可用，请告知用户稍后重试或改用官方来源。"

    results = response.get("results", [])
    if not results:
        return "未找到相关结果。"
    return "\n\n".join(
        f"标题: {r.get('title')}\n内容: {r.get('content')}\n链接: {r.get('url')}"
        for r in results
    )

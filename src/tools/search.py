import asyncio
import logging
from duckduckgo_search import DDGS

logger = logging.getLogger(__name__)

async def search_web(query: str, max_results: int = 4) -> str:
    """异步执行 DuckDuckGo 搜索并格式化纯文本输出"""
    def _sync_ddg():
        results = []
        try:
            with DDGS() as ddgs:
                for r in ddgs.text(query, max_results=max_results):
                    results.append(f"标题: {r.get('title')}\n摘要: {r.get('body')}\n链接: {r.get('href')}")
        except Exception as e:
            logger.error(f"DuckDuckGo search error: {e}")
            return ""
        return "\n\n".join(results)

    return await asyncio.to_thread(_sync_ddg)
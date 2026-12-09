"""
检索重排序模块（src.agent.reranker）：两阶段检索的第二阶段（Cross-Encoder 精排）。

【为什么向量检索之后要加 Reranker？】
- 向量粗召回（Bi-Encoder）把问题和切片各自独立编码算余弦相似度，速度快但容易混入“字面相似、答非所问”的噪音块；
- Reranker（Cross-Encoder，如硅基流动 Qwen/Qwen3-Reranker-8B）把「问题 + 候选父块原文」放在一起逐字交叉打分，
  能把真正能回答问题的章节精准顶到第 1 位，并用分数门槛（RERANK_MIN_SCORE）踢掉凑数的无关片段。

【容错降级（Fallback）保障】：
- 若候选父块 <= 1 条、未开启 RERANK_ENABLED、或外部 /v1/rerank 接口偶发超时报错，
  自动无缝回退到第一阶段的原始向量排序结果，绝不会导致用户提问失败。
"""
import logging
from typing import Any

import httpx

from src.core.config import get_settings
from src.core.retry import retry_async

logger = logging.getLogger(__name__)


async def _post_rerank_api(
    *,
    url: str,
    api_key: str,
    model: str,
    query: str,
    documents: list[str],
    top_n: int,
) -> list[dict[str, Any]]:
    """调用标准 /v1/rerank HTTP 接口，返回按相关性降序排列的 results 列表。"""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "query": query,
        "documents": documents,
        "top_n": top_n,
        "return_documents": False,
    }
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data.get("results", [])


async def rerank_parent_docs(
    query: str,
    parent_docs: list[dict[str, Any]],
    *,
    top_n: int | None = None,
    min_score: float | None = None,
) -> list[dict[str, Any]]:
    """
    对回捞去重后的候选父块列表执行交叉编码器重排序与低分噪音剔除。

    参数：
    - query       : 用户原始提问
    - parent_docs : 候选父块字典列表（每项含 parent_id / source_file / full_context）
    - top_n       : 最终最多保留几个父块（默认读配置 RERANK_TOP_N=4）
    - min_score   : 最低相关性得分门槛（默认读配置 RERANK_MIN_SCORE=0.10）
    """
    if not parent_docs:
        return []

    settings = get_settings()
    effective_top_n = top_n if top_n is not None else settings.RERANK_TOP_N
    effective_min_score = min_score if min_score is not None else settings.RERANK_MIN_SCORE

    # 无需调用远程接口的短路场景：未启用 Rerank 或只有 1 个候选父块
    if not settings.RERANK_ENABLED or len(parent_docs) <= 1:
        return parent_docs[:effective_top_n]

    api_key = (
        settings.RERANK_API_KEY.strip()
        or settings.EMBEDDING_API_KEY.strip()
        or settings.DASHSCOPE_API_KEY.strip()
    )
    url = settings.RERANK_BASE_URL.strip()
    if not api_key or not url:
        return parent_docs[:effective_top_n]

    # 截取每个父块前 3000 字符送入 Reranker，控制单次请求延迟与 Token 消耗
    doc_texts = [str(doc.get("full_context", ""))[:3000] for doc in parent_docs]
    req_top_n = min(effective_top_n, len(parent_docs))

    try:
        results = await retry_async(
            lambda: _post_rerank_api(
                url=url,
                api_key=api_key,
                model=settings.RERANK_MODEL,
                query=query,
                documents=doc_texts,
                top_n=req_top_n,
            ),
            max_retries=2,
            base_delay=1.0,
        )
        if not results:
            return parent_docs[:effective_top_n]

        # 按 relevance_score 从高到低排序，并用 min_score 剔除凑数的无关噪音块
        ordered_results = sorted(
            results,
            key=lambda item: float(item.get("relevance_score", 0.0)),
            reverse=True,
        )

        filtered_docs: list[dict[str, Any]] = []
        for item in ordered_results:
            idx = item.get("index")
            score = float(item.get("relevance_score", 0.0))
            if isinstance(idx, int) and 0 <= idx < len(parent_docs):
                if score >= effective_min_score:
                    filtered_docs.append(parent_docs[idx])

        # 保底策略：若所有候选分数都偏低（例如宽泛概念提问），至少保留排第 1 名的最相关父块
        if not filtered_docs:
            best_idx = ordered_results[0].get("index")
            if isinstance(best_idx, int) and 0 <= best_idx < len(parent_docs):
                filtered_docs.append(parent_docs[best_idx])

        logger.info(
            "Reranked %d candidate parents -> kept %d (top_score=%.3f)",
            len(parent_docs),
            len(filtered_docs[:effective_top_n]),
            float(ordered_results[0].get("relevance_score", 0.0)),
        )
        return filtered_docs[:effective_top_n]

    except Exception as exc:
        # 优雅降级：Rerank 服务偶发抖动时回退到向量原始顺序，保证问答不中断
        logger.warning("Rerank failed, falling back to vector order: %s", exc)
        return parent_docs[:effective_top_n]

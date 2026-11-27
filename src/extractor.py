"""
知识三元组抽取：用 LLM 从笔记片段里抽「实体 → 关系 → 实体」，供 GraphRAG 建图。

产出写入 knowledge_edges（见 pipeline.py），整理模式据此算图谱拓扑、给双链建议。

注意：抽取模型走 OpenAI 兼容接口（ChatOpenAI），而不是 DashScope 原生 Generation API，
因为 qwen3.8-flash 这类新模型只支持 OpenAI/Anthropic 协议。
"""
import json
import re
import logging
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage
from src.config import settings
from src.retry import retry_async

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """你是一个专业的知识图谱架构师。
请仔细阅读以下技术笔记内容，提取其中核心的技术概念与实体（如：RAG, Qdrant, AWQ, 向量检索），以及它们之间的关系。

硬性约束：
1. 实体名称必须是简短明确的名词或术语（严禁超过 8 个字，绝对不要将整句长短语作为实体）。
2. 关系保持简明动宾结构（例如：“依赖”, “用于”, “基于”）。
3. 严格以 JSON 数组格式返回：
[
  {"source": "实体A", "relation": "关系描述", "target": "实体B"}
]
4. 若无实质技术概念，直接返回空数组 []。"""

# 三元组抽取模型：走 OpenAI 兼容接口（compatible-mode），与学习模型一致
extraction_llm = ChatOpenAI(
    model=settings.EXTRACTION_MODEL,
    openai_api_key=settings.DASHSCOPE_API_KEY,
    openai_api_base=settings.QWEN_BASE_URL,  # https://dashscope-intl.aliyuncs.com/compatible-mode/v1
    temperature=0
)

async def extract_triplets_with_qwen(text: str) -> list[dict] | None:
    """异步调用 Qwen 从文本抽取三元组。

    返回 [{source, relation, target}, ...]；若重试耗尽仍失败则返回 None（表示「失败」，
    与「成功但没三元组(返回 [])」区分开，便于上层标记 partial 以便下次补回）。
    """
    # 太短的文本抽不出有效实体，直接跳过，省一次 LLM 调用
    if len(text.strip()) < 40:
        return []

    async def _call_llm():
        resp = await extraction_llm.ainvoke([
            SystemMessage(content=EXTRACTION_PROMPT),
            HumanMessage(content=f"笔记内容片段：\n{text[:2000]}")  # 只喂前 2000 字，限制 token
        ])
        raw_out = (resp.content or "").strip()
        # 模型偶尔会额外输出解释文字，用正则只抓 JSON 数组部分
        json_match = re.search(r"\[\s*\{.*?\}\s*\]", raw_out, re.DOTALL)
        if json_match:
            return json.loads(json_match.group(0))
        elif raw_out.strip() == "[]":
            return []
        return []

    try:
        # 重试包裹：外部调用抖动时自动重试
        return await retry_async(_call_llm)
    except Exception as e:
        # 重试耗尽仍失败：返回 None 表示「失败」，让上层标记 partial 以便下次补回
        logger.warning(f"Failed to extract triplets via Qwen (after retries): {e}")
        return None

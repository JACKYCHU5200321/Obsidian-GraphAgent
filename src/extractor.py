"""
知识三元组抽取：用 LLM 从笔记片段里抽「实体 → 关系 → 实体」，供 GraphRAG 建图。

产出写入 knowledge_edges（见 pipeline.py），整理模式据此算图谱拓扑、给双链建议。

注意：
- 抽取模型走 OpenAI 兼容接口（ChatOpenAI），因为 qwen3.8-flash 这类新模型只支持 OpenAI/Anthropic 协议；
- 用结构化输出（function calling）让模型直接返回 TripletList 结构，不再靠正则抓 JSON。
"""
import logging
from pydantic import BaseModel, Field
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage
from src.config import settings
from src.retry import retry_async

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """你是一个专业的知识图谱架构师。
请仔细阅读以下技术笔记内容，提取其中核心的技术概念与实体（如：RAG, Qdrant, AWQ, 向量检索），以及它们之间的关系。

约束：
1. 实体名称必须是简短明确的名词或术语（严禁超过 8 个字，绝对不要将整句长短语作为实体）。
2. 关系保持简明动宾结构（例如："依赖", "用于", "基于"）。
3. 若无实质技术概念，返回空列表。"""

# ---- 三元组的结构化 schema ----
class Triplet(BaseModel):
    """一条知识三元组：实体A → 关系 → 实体B"""
    source: str = Field(description="源实体（简短名词或术语）")
    relation: str = Field(description="关系（简明动宾结构）")
    target: str = Field(description="目标实体（简短名词或术语）")

class TripletList(BaseModel):
    """抽取出的所有三元组"""
    triplets: list[Triplet] = Field(description="抽取出的所有三元组")

# 三元组抽取模型：走 OpenAI 兼容接口（compatible-mode），与学习模型一致
extraction_llm = ChatOpenAI(
    model=settings.EXTRACTION_MODEL,
    openai_api_key=settings.DASHSCOPE_API_KEY,
    openai_api_base=settings.QWEN_BASE_URL,  # https://dashscope-intl.aliyuncs.com/compatible-mode/v1
    temperature=0
)

# 结构化抽取器：用 function calling 让模型直接返回 TripletList，不再靠正则抓 JSON
structured_extractor = extraction_llm.with_structured_output(TripletList, method="function_calling")

async def extract_triplets_with_qwen(text: str) -> list[dict] | None:
    """异步调用 Qwen 从文本抽取三元组。

    返回 [{source, relation, target}, ...]；若重试耗尽仍失败则返回 None（表示「失败」，
    与「成功但没三元组(返回 [])」区分开，便于上层标记 partial 以便下次补回）。
    """
    # 太短的文本抽不出有效实体，直接跳过，省一次 LLM 调用
    if len(text.strip()) < 40:
        return []

    try:
        # 重试包裹：外部调用抖动时自动重试
        result = await retry_async(lambda: structured_extractor.ainvoke([
            SystemMessage(content=EXTRACTION_PROMPT),
            HumanMessage(content=f"笔记内容片段：\n{text[:2000]}")  # 只喂前 2000 字，限制 token
        ]))
        # 把 Pydantic 对象转成 dict 列表，供上层拼知识边
        return [t.model_dump() for t in result.triplets]
    except Exception as e:
        # 重试耗尽仍失败：返回 None 表示「失败」，让上层标记 partial 以便下次补回
        logger.warning(f"Failed to extract triplets via Qwen (after retries): {e}")
        return None

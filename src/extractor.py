"""
知识三元组抽取：用 LLM 从笔记片段里抽「实体 → 关系 → 实体」，供 GraphRAG 建图。

产出写入 knowledge_edges（见 pipeline.py），整理模式据此算图谱拓扑、给双链建议。
"""
import json
import re
import asyncio
import logging
import dashscope
from dashscope import Generation
from src.config import settings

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

async def extract_triplets_with_qwen(text: str) -> list[dict]:
    """异步调用 Qwen 从文本抽取三元组，返回 [{source, relation, target}, ...]。"""
    # 太短的文本抽不出有效实体，直接跳过，省一次 LLM 调用
    if len(text.strip()) < 40:
        return []

    def _call_llm():
        try:
            resp = Generation.call(
                model="qwen-plus",  # 轻量模型足够，控制成本
                messages=[
                    {"role": "system", "content": EXTRACTION_PROMPT},
                    {"role": "user", "content": f"笔记内容片段：\n{text[:2000]}"}  # 只喂前 2000 字，限制 token
                ],
                result_format="message",
                api_key=settings.DASHSCOPE_API_KEY
            )
            if resp.status_code == 200:
                raw_out = resp.output.choices[0].message.content.strip()
                # 模型偶尔会额外输出解释文字，用正则只抓 JSON 数组部分
                json_match = re.search(r"\[\s*\{.*?\}\s*\]", raw_out, re.DOTALL)
                if json_match:
                    return json.loads(json_match.group(0))
                elif raw_out.strip() == "[]":
                    return []
            return []
        except Exception as e:
            # 抽取失败不致命：返回空列表即可，不阻塞整篇入库
            logger.warning(f"Failed to extract triplets via Qwen: {e}")
            return []

    # Generation.call 是同步阻塞 API，丢线程池执行，避免卡住事件循环
    return await asyncio.to_thread(_call_llm)

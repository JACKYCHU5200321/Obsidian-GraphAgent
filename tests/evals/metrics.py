"""
轻量透明版 RAGAS 核心评估指标实现（tests.evals.metrics）。

【本文件实现了哪两类指标？】
一、确定性检索硬指标（纯数学计算，零大模型调用、100% 客观）：
1. Hit Rate@K（命中率）：期望的来源笔记是否出现在检索出的前 K 个块里（0.0 或 1.0）。
2. MRR（Mean Reciprocal Rank，倒数排名）：期望笔记第一次出现在第 r 位，得分为 1/r（排第 1 得 1.0，排第 2 得 0.5）。

二、RAGAS 论文核心软指标（LLM-as-a-Judge，使用 deepseek-flash 结构化打分）：
3. Context Precision@K（上下文精确率 —— 衡量检索「准不准、排序好不好」）：
   - 让裁判模型逐个判断检索出的第 k 个片段对回答问题是否有用（v_k ∈ {0, 1}）；
   - 按排名加权计算 Average Precision：
     Context Precision = sum_{k=1..K}( Precision@k * v_k ) / sum_{k=1..K}( v_k )
   - 含义：不仅要求捞得准，而且真正有用的片段排得越靠前，得分越高（满分 1.0）。

4. Context Recall（上下文召回率 —— 衡量检索「全不全、有没有漏知识点」）：
   - 让裁判模型把「标准参考答案（ground_truth）」拆解为若干条独立的原子知识点（Statements）；
   - 逐条核对每条知识点能否在检索出的上下文中找到依据（supported ∈ {True, False}）；
   - Context Recall = 有依据支撑的知识点条数 / 标准答案总知识点条数（满分 1.0），并输出具体漏掉了哪几条。

5. Faithfulness（回答忠实度 —— 可选开启，衡量生成回答「有没有瞎编幻觉」）：
   - 让裁判模型把 AI 生成的回答拆解为若干条断言，逐条核对是否均能由检索出的上下文推导得出；
   - Faithfulness = 有据可查的断言数 / 回答总断言数（满分 1.0）。
"""
from dataclasses import dataclass, field
from functools import lru_cache

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from src.core.config import get_settings
from src.core.retry import retry_async


# ==============================================================================
# 1. 纯数学确定性指标（可离线单测）
# ==============================================================================
def compute_hit_rate(retrieved_files: list[str], expected_files: list[str]) -> float:
    """计算 Hit Rate@K：只要命中任意一篇期望来源笔记即记 1.0，否则记 0.0。"""
    if not expected_files:
        return 1.0
    expected_set = {f.strip().replace("\\", "/") for f in expected_files if f.strip()}
    for rf in retrieved_files:
        if rf.strip().replace("\\", "/") in expected_set:
            return 1.0
    return 0.0


def compute_mrr(retrieved_files: list[str], expected_files: list[str]) -> float:
    """计算倒数排名 RR：第一篇命中期望笔记的位置为 rank（从 1 开始），返回 1 / rank。"""
    if not expected_files:
        return 1.0
    expected_set = {f.strip().replace("\\", "/") for f in expected_files if f.strip()}
    # 对来源文件保序去重后计算首次命中的排位
    unique_ordered = list(dict.fromkeys(rf.strip().replace("\\", "/") for rf in retrieved_files))
    for idx, rf in enumerate(unique_ordered, start=1):
        if rf in expected_set:
            return 1.0 / idx
    return 0.0


def compute_average_precision(relevances: list[bool]) -> float:
    """
    RAGAS Context Precision 的纯数学核 —— Average Precision@K 公式：
        AP@K = sum_{k=1..K}( (前 k 个中相关的个数 / k) * I(第 k 个相关) ) / 总相关个数

    举例直觉：
    - [True, True, False]  -> (1/1 + 2/2) / 2 = 1.00（有用的全排最前面，满分）
    - [False, True, True]  -> (1/2 + 2/3) / 2 = 0.583（第 1 个是噪音，扣排名分）
    - [False, False, False] -> 0.00（全都没用，0 分）
    """
    total_relevant = sum(1 for r in relevances if r)
    if total_relevant == 0:
        return 0.0

    hit_so_far = 0
    weighted_sum = 0.0
    for rank, is_rel in enumerate(relevances, start=1):
        if is_rel:
            hit_so_far += 1
            precision_at_k = hit_so_far / rank
            weighted_sum += precision_at_k

    return weighted_sum / total_relevant


# ==============================================================================
# 2. LLM-as-a-Judge 结构化打分 Schema（Pydantic 强约束）
# ==============================================================================
class ChunkVerdict(BaseModel):
    """裁判对单个检索片段的相关性判定。"""

    chunk_index: int = Field(description="片段序号（从 1 开始）")
    useful: bool = Field(description="该片段是否包含回答问题或支撑参考答案的有效信息")
    reason: str = Field(description="一句话简短判定理由（不超过 30 字）")


class PrecisionJudgment(BaseModel):
    """Context Precision 整体结构化输出。"""

    verdicts: list[ChunkVerdict] = Field(description="按顺序对每个检索片段的有用性判定")


class StatementAttribution(BaseModel):
    """单条原子事实的归因核对结果。"""

    statement: str = Field(description="拆解出的单条独立事实知识点")
    supported: bool = Field(description="该知识点能否从提供的检索上下文中找到依据")


class RecallOrFaithfulnessJudgment(BaseModel):
    """Context Recall 与 Faithfulness 共用的「拆解事实 + 逐条归因」结构。"""

    attributions: list[StatementAttribution] = Field(description="所有原子事实及其是否有上下文依据")


@dataclass
class EvalSampleResult:
    """单道评测题的完整得分与可解释诊断明细。"""

    question: str
    expected_files: list[str]
    retrieved_files: list[str]
    hit_rate: float
    mrr: float
    context_precision: float
    context_recall: float
    faithfulness: float | None = None
    noisy_chunks: list[str] = field(default_factory=list)
    missing_statements: list[str] = field(default_factory=list)
    hallucinated_statements: list[str] = field(default_factory=list)


# ==============================================================================
# 3. 裁判大模型封装（默认复用极速低成本的 ROUTER_MODEL = deepseek-flash）
# ==============================================================================
@lru_cache(maxsize=1)
def get_judge_llm() -> ChatOpenAI:
    """获取评测裁判模型（temperature=0 保证打分稳定可复现）。"""
    settings = get_settings()
    return ChatOpenAI(
        model=settings.ROUTER_MODEL,
        openai_api_key=settings.DEEPSEEK_API_KEY,
        openai_api_base=settings.DEEPSEEK_BASE_URL,
        temperature=0,
    )


PRECISION_JUDGE_PROMPT = """你是一位严格的 RAG 检索质量评测裁判。
给定【用户问题】、【标准参考答案】以及检索系统召回的【K 个上下文片段】（编号 1..K）。
请逐个判断每个片段是否对回答该问题提供了实质性的有用信息（useful=true/false），并给出简短理由。
注意：哪怕片段来自同一主题，只要完全不包含回答本题所需的信息，也必须判为 false。"""

RECALL_JUDGE_PROMPT = """你是一位严格的 RAG 召回完整性评测裁判。
请将【标准参考答案】拆解为 2~6 条核心且独立的原子事实陈述（statement），
然后逐条核对：仅凭给定的【检索上下文】，能否支撑或推导出这条事实（supported=true/false）？"""

FAITHFULNESS_JUDGE_PROMPT = """你是一位严格的 AI 幻觉检测裁判。
请将【AI 生成的回答】拆解为若干条核心事实断言（statement），
然后逐条核对：这条断言是否能在给定的【检索上下文】中找到明确依据（supported=true/false）？
凡是上下文未提及而 AI 自行编造或过度引申的事实，一律判为 false。"""


async def judge_context_precision(
    question: str,
    ground_truth: str,
    contexts: list[str],
) -> tuple[float, list[str]]:
    """
    调用裁判模型评估 Context Precision@K。
    返回：(precision 得分, 被判为噪音的片段简述列表)
    """
    if not contexts:
        return 0.0, []

    numbered_chunks = "\n\n".join(
        f"--- [片段 {idx}] ---\n{ctx[:1500]}" for idx, ctx in enumerate(contexts, start=1)
    )
    structured_judge = get_judge_llm().with_structured_output(
        PrecisionJudgment,
        method="function_calling",
    )
    res: PrecisionJudgment = await retry_async(
        lambda: structured_judge.ainvoke(
            [
                SystemMessage(content=PRECISION_JUDGE_PROMPT),
                HumanMessage(
                    content=(
                        f"【用户问题】：{question}\n"
                        f"【标准参考答案】：{ground_truth}\n\n"
                        f"【检索出的上下文片段】：\n{numbered_chunks}"
                    )
                ),
            ]
        )
    )

    verdict_map = {v.chunk_index: v for v in res.verdicts}
    relevances: list[bool] = []
    noisy_notes: list[str] = []
    for idx in range(1, len(contexts) + 1):
        v = verdict_map.get(idx)
        is_useful = bool(v and v.useful)
        relevances.append(is_useful)
        if not is_useful:
            reason = v.reason if v else "未判定"
            noisy_notes.append(f"片段#{idx}: {reason}")

    return compute_average_precision(relevances), noisy_notes


async def judge_context_recall(
    ground_truth: str,
    contexts: list[str],
) -> tuple[float, list[str]]:
    """
    调用裁判模型评估 Context Recall。
    返回：(recall 得分, 未被检索出来的漏检知识点列表)
    """
    if not ground_truth.strip():
        return 1.0, []
    if not contexts:
        return 0.0, [ground_truth.strip()]

    merged_context = "\n\n---\n\n".join(ctx[:2000] for ctx in contexts)
    structured_judge = get_judge_llm().with_structured_output(
        RecallOrFaithfulnessJudgment,
        method="function_calling",
    )
    res: RecallOrFaithfulnessJudgment = await retry_async(
        lambda: structured_judge.ainvoke(
            [
                SystemMessage(content=RECALL_JUDGE_PROMPT),
                HumanMessage(
                    content=(
                        f"【标准参考答案】：\n{ground_truth}\n\n"
                        f"【检索上下文】：\n{merged_context}"
                    )
                ),
            ]
        )
    )

    if not res.attributions:
        return 0.0, ["裁判未能拆解出有效事实"]

    supported_count = sum(1 for item in res.attributions if item.supported)
    missing = [item.statement for item in res.attributions if not item.supported]
    score = supported_count / len(res.attributions)
    return score, missing


async def judge_faithfulness(
    answer: str,
    contexts: list[str],
) -> tuple[float, list[str]]:
    """
    调用裁判模型评估 AI 回答的 Faithfulness（忠实度 / 防幻觉）。
    返回：(faithfulness 得分, 无依据的幻觉断言列表)
    """
    if not answer.strip():
        return 0.0, ["回答为空"]
    if not contexts:
        return 0.0, ["无任何检索上下文支撑"]

    merged_context = "\n\n---\n\n".join(ctx[:2000] for ctx in contexts)
    structured_judge = get_judge_llm().with_structured_output(
        RecallOrFaithfulnessJudgment,
        method="function_calling",
    )
    res: RecallOrFaithfulnessJudgment = await retry_async(
        lambda: structured_judge.ainvoke(
            [
                SystemMessage(content=FAITHFULNESS_JUDGE_PROMPT),
                HumanMessage(
                    content=(
                        f"【AI 生成的回答】：\n{answer}\n\n"
                        f"【检索上下文】：\n{merged_context}"
                    )
                ),
            ]
        )
    )

    if not res.attributions:
        return 1.0, []

    supported_count = sum(1 for item in res.attributions if item.supported)
    hallucinated = [item.statement for item in res.attributions if not item.supported]
    score = supported_count / len(res.attributions)
    return score, hallucinated

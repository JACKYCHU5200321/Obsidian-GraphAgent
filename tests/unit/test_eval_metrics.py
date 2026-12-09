"""
RAGAS 评估核心数学指标离线单元测试（tests/unit/test_eval_metrics.py）。
"""
import pytest

from tests.evals.metrics import compute_average_precision, compute_hit_rate, compute_mrr


def test_hit_rate_and_mrr_calculations():
    """验证 Hit Rate@K 和 MRR（含重复父块来源去重后的排位计算）。"""
    retrieved = ["AI/Intro.md", "AI/Intro.md", "AI/RAG.md", "Ops/Docker.md"]

    # 期望笔记排在去重后的第 2 位 -> Hit=1.0, MRR=1/2=0.5
    assert compute_hit_rate(retrieved, ["AI/RAG.md"]) == 1.0
    assert compute_mrr(retrieved, ["AI/RAG.md"]) == pytest.approx(0.5)

    # 期望笔记排第 1 位 -> MRR=1.0
    assert compute_mrr(retrieved, ["AI/Intro.md"]) == pytest.approx(1.0)

    # 未命中 -> 0.0
    assert compute_hit_rate(retrieved, ["AI/NotFound.md"]) == 0.0
    assert compute_mrr(retrieved, ["AI/NotFound.md"]) == 0.0


def test_ragas_context_precision_average_precision_formula():
    """验证 RAGAS Context Precision@K 的排名加权特性：相关片段排越前得分越高。"""
    # 有用片段全排最前 -> 满分 1.0
    assert compute_average_precision([True, True, False, False]) == pytest.approx(1.0)

    # [True, False, True] -> (1/1 + 2/3) / 2 = 0.8333...
    assert compute_average_precision([True, False, True]) == pytest.approx((1.0 + 2 / 3) / 2)

    # [False, True, True] -> (1/2 + 2/3) / 2 = 0.5833...（排在后面的得分显著低于上面）
    assert compute_average_precision([False, True, True]) == pytest.approx((0.5 + 2 / 3) / 2)

    # 全不相关或空结果 -> 0.0
    assert compute_average_precision([False, False]) == 0.0
    assert compute_average_precision([]) == 0.0

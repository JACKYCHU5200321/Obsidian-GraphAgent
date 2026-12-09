"""
Phase 3 读侧 Agent（src.agent）单元测试。

覆盖范围：
1. retriever.py      : 学习模式按 target_folder（含子文件夹）过滤检索真正生效；
2. graph_analyzer.py : NetworkX 核心枢纽与孤岛分析输出完整简报；
3. workflow.py       : 路由决策（learning/organize/skip_retrieval）与历史轮次裁剪；
4. truncator.py      : 超长文本安全截断。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from src.agent import reranker, retriever
from src.agent.graph_analyzer import build_and_analyze_subgraph
from src.agent.truncator import truncate_to_max_tokens
from src.agent.workflow import route_after_router, trim_conversation_history


async def test_retriever_filters_by_target_folder_recursively(
    test_settings,
    monkeypatch: pytest.MonkeyPatch,
):
    """验证学习模式选择 target_folder='AI' 时，只检索 AI 及 AI/子目录 下的笔记，不会混入其它目录。"""
    monkeypatch.setattr(retriever, "get_settings", lambda: test_settings)
    monkeypatch.setattr(reranker, "get_settings", lambda: test_settings)
    monkeypatch.setattr(retriever, "get_embeddings", AsyncMock(return_value=[[0.1, 0.2]]))

    captured_kwargs = {}

    class FakeFileRepo:
        async def list_indexed_files(self, limit: int = 2000):
            return [
                {"_id": "AI/RAG.md", "folder_path": "AI"},
                {"_id": "AI/Agent/LangGraph.md", "folder_path": "AI/Agent"},
                {"_id": "AIGC/Midjourney.md", "folder_path": "AIGC"},  # 前缀相似但不属于 AI/
            ]

    class FakeDocRepo:
        async def search_children(self, query_vector, **kwargs):
            captured_kwargs.update(kwargs)
            return [SimpleNamespace(payload={"parent_id": "p1"})]

        async def get_parents_by_ids(self, parent_ids):
            return {"p1": {"parent_id": "p1", "source_file": "AI/RAG.md", "full_context": "RAG 原文"}}

    ctx = await retriever.advanced_retrieve(
        "什么是 RAG",
        target_folder="AI",
        doc_repo=FakeDocRepo(),
        file_repo=FakeFileRepo(),
    )

    # 确认精准匹配了 AI 与 AI/Agent，绝未误匹配 AIGC
    assert captured_kwargs["folder_files"] == ["AI/RAG.md", "AI/Agent/LangGraph.md"]
    assert "【来源笔记: AI/RAG.md】" in ctx
    assert "RAG 原文" in ctx


async def test_graph_analyzer_identifies_core_and_islands():
    """验证 NetworkX 能正确找出核心枢纽概念和孤立知识岛屿。"""

    class FakeGraphRepo:
        async def find_edges(self, **_kwargs):
            return [
                # 主连通块（中心是 RAG）
                {"source_node": "RAG", "relation": "依赖", "target_node": "Qdrant", "from_file": "AI/RAG.md"},
                {"source_node": "RAG", "relation": "结合", "target_node": "LLM", "from_file": "AI/RAG.md"},
                {"source_node": "RAG", "relation": "使用", "target_node": "Embedding", "from_file": "AI/RAG.md"},
                {"source_node": "RAG", "relation": "包含", "target_node": "Rerank", "from_file": "AI/RAG.md"},
                {"source_node": "LLM", "relation": "基于", "target_node": "Transformer", "from_file": "AI/LLM.md"},
                # 孤岛小块（2 个节点，未与主干相连）
                {"source_node": "Docker", "relation": "运行", "target_node": "VHDX", "from_file": "Ops/Disk.md"},
            ]

    report = await build_and_analyze_subgraph(folder="AI", graph_repo=FakeGraphRepo())
    assert "**RAG**" in report
    assert "孤岛节点" in report
    assert "Docker" in report and "VHDX" in report
    assert "[[RAG]]" in report


def test_workflow_routing_and_history_trimming():
    """验证路由分支规则（organize / skip_retrieval / retrieve）以及最近 N 轮历史裁剪。"""
    assert route_after_router({"intent": "organize", "skip_retrieval": False}) == "organize_graph"
    assert route_after_router({"intent": "learning", "skip_retrieval": True}) == "learning_agent"
    assert route_after_router({"intent": "learning", "skip_retrieval": False}) == "retrieve"

    msgs = []
    for i in range(8):
        msgs.append(HumanMessage(content=f"Q{i}"))
        msgs.append(AIMessage(content=f"A{i}"))
    trimmed = trim_conversation_history(msgs, max_turns=3)
    assert len(trimmed) == 6
    assert trimmed[0].content == "Q5"
    assert trimmed[-1].content == "A7"


def test_truncator_clips_long_text():
    """验证超长文本会被截断并附带警示标注，短文本原样返回。"""
    assert truncate_to_max_tokens("短文本", max_tokens=100) == "短文本"
    long_text = "word " * 500
    clipped = truncate_to_max_tokens(long_text, max_tokens=20)
    assert "安全截断" in clipped
    assert len(clipped) < len(long_text)


async def test_reranker_reorders_filters_noise_and_falls_back(
    test_settings,
    monkeypatch: pytest.MonkeyPatch,
):
    """验证 Reranker 能把高分父块顶到第 1 位并剔除低分噪音；接口异常时优雅降级回原顺序。"""
    test_settings.RERANK_ENABLED = True
    test_settings.RERANK_API_KEY = "fake-rerank-key"
    test_settings.RERANK_MIN_SCORE = 0.15
    test_settings.RERANK_TOP_N = 2
    monkeypatch.setattr(reranker, "get_settings", lambda: test_settings)

    candidates = [
        {"parent_id": "p0", "source_file": "Noise.md", "full_context": "无关噪音"},
        {"parent_id": "p1", "source_file": "LlamaIndex.md", "full_context": "LlamaIndex 正确干货"},
        {"parent_id": "p2", "source_file": "LowScore.md", "full_context": "擦边低分内容"},
    ]

    # 1. 模拟 Rerank 返回：原本排第 2 的 p1 得分 0.92 逆袭第 1，p0/p2 均低于 0.15 门槛被剔除
    monkeypatch.setattr(
        reranker,
        "_post_rerank_api",
        AsyncMock(
            return_value=[
                {"index": 1, "relevance_score": 0.92},
                {"index": 2, "relevance_score": 0.08},
                {"index": 0, "relevance_score": 0.01},
            ]
        ),
    )
    ranked = await reranker.rerank_parent_docs("LlamaIndex 怎么配", candidates)
    assert [d["parent_id"] for d in ranked] == ["p1"]

    # 2. 模拟外部接口超时崩溃 -> 优雅降级返回原始向量前 top_n 条，不抛异常
    monkeypatch.setattr(
        reranker,
        "_post_rerank_api",
        AsyncMock(side_effect= RuntimeError("rerank service timeout")),
    )
    fallback = await reranker.rerank_parent_docs("LlamaIndex 怎么配", candidates)
    assert [d["parent_id"] for d in fallback] == ["p0", "p1"]

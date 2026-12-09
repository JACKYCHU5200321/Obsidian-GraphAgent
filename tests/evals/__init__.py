"""
RAG / Agent 量化评估层（tests.evals）。

在企业 SDLC 测试金字塔中位于顶层：
- tests/unit/        : 测单个函数逻辑对不对（毫秒级、离线）
- tests/integration/ : 测 API 接口与分层协作对不对（秒级、离线）
- tests/evals/       : 测 RAG 检索「准不准、全不全」以及 Agent 回答「有没有幻觉」（按需运行）
"""

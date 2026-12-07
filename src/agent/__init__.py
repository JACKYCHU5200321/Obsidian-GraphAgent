"""
读侧智能体编排域（src.agent）。

内部模块分工：
- prompts.py        : 集中式 Prompt 管理中心
- state.py          : LangGraph 状态机共享状态定义（AgentState）
- retriever.py      : 两级父子检索（支持单文件 + 文件夹范围过滤）
- graph_analyzer.py : NetworkX 轻量 GraphRAG 拓扑与孤岛分析
- truncator.py      : tiktoken 上下文安全截断（词表缓存在 E 盘）
- tools/search.py   : Tavily 联网搜索工具
- workflow.py       : 统一编排「学习模式 + 整理模式」的 LangGraph 状态机与 Checkpointer 生命周期管理
"""

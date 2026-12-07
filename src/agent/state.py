"""
Agent 状态机共享状态定义（src.agent.state）。
"""
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """LangGraph 状态机在各个节点之间传递的共享上下文。"""

    messages: Annotated[list[BaseMessage], add_messages]
    """完整多轮对话历史（add_messages 归约器会自动追加新消息，不覆盖历史）。"""

    query: str
    """当前轮次的用户原始提问。"""

    selected_files: list[str]
    """用户显式选定的单篇或多篇目标笔记相对路径。"""

    target_folder: str
    """用户选定的目标文件夹路径（学习模式和整理模式均生效）。"""

    intent: str
    """意图路由结果：'learning' 或 'organize'。"""

    force_intent: str
    """前端手动指定的模式；非空时直接采纳并跳过路由 LLM 调用。"""

    skip_retrieval: bool
    """是否跳过本地检索（直接问答，不注入本地笔记上下文）。"""

    retrieved_context: str
    """学习模式本地向量检索回捞出的父块原文。"""

    graph_analysis: str
    """整理模式 NetworkX 计算出的知识图谱拓扑简报。"""

"""
Agent 状态机中枢（src.agent.workflow）：统一编排「学习模式」与「整理模式」。

【Phase 3 架构收口后的完整状态图】：
- 学习模式：router → (retrieve / 直接进入) → learning_agent ⇄ tools(web_search) → END
- 整理模式：router → organize_graph(NetworkX 拓扑) → organize_agent(DeepSeek 流式生成) → END

【3 大工程升级】：
1. 整理模式完整收口进 LangGraph：新增 organize_agent 节点，流式输出和对话历史保存全部由
   LangGraph 统一托管，ChatService 不再手动调 DeepSeek 和手动 aupdate_state；
2. 提示词全部来自 src/agent/prompts.py，改风格只需改一个文件；
3. 异步非阻塞 Checkpointer + 优雅生命周期管理：
   - AsyncThreadMongoSaver 将同步 MongoDBSaver 的读写放入 asyncio.to_thread，彻底避免阻塞 FastAPI 事件循环；
   - 通过 AgentRuntime 懒加载管理连接，并在 FastAPI lifespan 关闭时调用 close_agent_runtime() 释放资源。
"""
import asyncio
import logging
from functools import lru_cache
from typing import Literal

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.mongodb import MongoDBSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel
from pymongo import MongoClient

from src.agent.graph_analyzer import build_and_analyze_subgraph
from src.agent.prompts import (
    LEARNING_SYSTEM_PROMPT,
    ORGANIZER_SYSTEM_PROMPT,
    ROUTER_SYSTEM_PROMPT,
)
from src.agent.retriever import advanced_retrieve
from src.agent.state import AgentState
from src.agent.tools.search import web_search
from src.agent.truncator import truncate_to_max_tokens
from src.core.config import get_settings

logger = logging.getLogger(__name__)


# ============ 1. 对话历史裁剪（防长对话撑爆上下文） ============
def trim_conversation_history(messages: list[BaseMessage], max_turns: int = 5) -> list[BaseMessage]:
    """只保留最近 max_turns 轮对话（一问一答为 2 条消息），防止 token 无限增长。"""
    if not messages:
        return []
    return messages[-(max_turns * 2) :]


# ============ 2. 懒加载多模型分工客户端 ============
@lru_cache(maxsize=1)
def get_router_llm() -> ChatOpenAI:
    """意图路由轻量模型（默认 deepseek-flash，极速低成本完成 learning/organize 二分类）。"""
    settings = get_settings()
    return ChatOpenAI(
        model=settings.ROUTER_MODEL,
        openai_api_key=settings.DEEPSEEK_API_KEY,
        openai_api_base=settings.DEEPSEEK_BASE_URL,
        temperature=0,
    )


@lru_cache(maxsize=1)
def get_organize_llm() -> ChatOpenAI:
    """整理模式深度推理模型（默认 deepseek-v4-pro，专注全局脉络梳理与双链规划）。"""
    settings = get_settings()
    return ChatOpenAI(
        model=settings.DEEPSEEK_MODEL,
        openai_api_key=settings.DEEPSEEK_API_KEY,
        openai_api_base=settings.DEEPSEEK_BASE_URL,
        temperature=0.3,
    )


@lru_cache(maxsize=1)
def get_learning_llm() -> ChatOpenAI:
    """学习模式主推理模型（Qwen，支持工具调用）。"""
    settings = get_settings()
    return ChatOpenAI(
        model=settings.LEARNING_MODEL,
        openai_api_key=settings.DASHSCOPE_API_KEY,
        openai_api_base=settings.QWEN_BASE_URL,
        temperature=0.5,
    )


# ============ 3. 非阻塞异步 Checkpointer 包装 ============
class AsyncThreadMongoSaver(MongoDBSaver):
    """
    将 MongoDBSaver 的异步接口显式调度到线程池（asyncio.to_thread）执行。

    【为什么需要这一层包装？】
    langgraph-checkpoint-mongodb 0.5.x 底层使用的是同步 pymongo.MongoClient；
    在 FastAPI 异步服务中如果直接调用同步网络 I/O，会卡住整个事件循环。
    丢到线程池后，MongoDB 读写期间 FastAPI 依然能流畅响应其它请求。
    """

    async def aget_tuple(self, config):
        return await asyncio.to_thread(self.get_tuple, config)

    async def aput(self, config, checkpoint, metadata, new_versions):
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes, task_id, task_path=""):
        return await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)


# ============ 4. 图节点实现 ============
class IntentResult(BaseModel):
    """结构化意图路由输出 Schema。"""

    intent: Literal["learning", "organize"]


async def router_node(state: AgentState) -> dict:
    """意图路由节点：前端手动指定则直接采纳，否则由 DeepSeek 结构化判定。"""
    forced = (state.get("force_intent") or "").strip().lower()
    if forced in ("learning", "organize"):
        return {"intent": forced}

    latest_query = state.get("query") or (state["messages"][-1].content if state.get("messages") else "")
    target_folder = state.get("target_folder") or ""
    selected_files = state.get("selected_files") or []

    structured_router = get_router_llm().with_structured_output(IntentResult, method="function_calling")
    result = await structured_router.ainvoke(
        [
            SystemMessage(content=ROUTER_SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    f"选定文件夹: {target_folder}\n"
                    f"文件数: {len(selected_files)}\n"
                    f"用户最新输入: {latest_query}"
                )
            ),
        ]
    )
    return {"intent": result.intent}


async def retrieve_node(state: AgentState) -> dict:
    """本地两阶段检索节点（Qdrant 粗召回 + Reranker 精排）：同时支持 selected_files 与 target_folder 过滤。"""
    latest_query = state.get("query") or str(state["messages"][-1].content)
    context = await advanced_retrieve(
        query=latest_query,
        selected_files=state.get("selected_files") or None,
        target_folder=state.get("target_folder") or None,
    )
    return {"retrieved_context": context}


learning_tools = [web_search]
tool_node = ToolNode(learning_tools)


async def learning_agent_node(state: AgentState) -> dict:
    """学习模式 ReAct 节点：结合本地笔记与历史对话作答，必要时自主调用 web_search。"""
    history = trim_conversation_history(list(state["messages"]), max_turns=5)

    system_content = LEARNING_SYSTEM_PROMPT
    if not state.get("skip_retrieval"):
        retrieved = truncate_to_max_tokens(
            state.get("retrieved_context") or "未匹配到特定本地切片",
            max_tokens=15000,
        )
        system_content += f"\n\n【本地笔记参考】:\n{retrieved}"

    llm_with_tools = get_learning_llm().bind_tools(learning_tools)
    res = await llm_with_tools.ainvoke([SystemMessage(content=system_content), *history])
    return {"messages": [res]}


async def organize_graph_node(state: AgentState) -> dict:
    """整理模式前置节点：用 NetworkX 本地计算选定范围的知识图谱拓扑与孤岛。"""
    report = await build_and_analyze_subgraph(
        folder=state.get("target_folder") or None,
        selected_files=state.get("selected_files") or None,
    )
    return {"graph_analysis": report}


async def organize_agent_node(state: AgentState) -> dict:
    """
    整理模式推理节点（Phase 3 新增，完整收口进 LangGraph）：
    结合拓扑简报与最近对话历史，由 DeepSeek 流式生成整理建议并自动写入对话历史。
    """
    history_msgs = list(state.get("messages") or [])
    # 去掉最后一条原始 HumanMessage（下方会拼成带拓扑简报的完整提问）
    trimmed_history = trim_conversation_history(history_msgs[:-1], max_turns=5)
    safe_graph = truncate_to_max_tokens(state.get("graph_analysis") or "", max_tokens=12000)

    target_desc = state.get("target_folder") or (
        ", ".join(state.get("selected_files") or []) or "全局知识库"
    )
    current_prompt = (
        f"【整理目标】: {target_desc}\n"
        f"【用户诉求】: {state.get('query', '')}\n\n"
        f"{safe_graph}"
    )

    messages = [
        SystemMessage(content=ORGANIZER_SYSTEM_PROMPT),
        *trimmed_history,
        HumanMessage(content=current_prompt),
    ]
    res = await get_organize_llm().ainvoke(messages)
    return {"messages": [res]}


# ============ 5. 构建状态图 ============
def route_after_router(state: AgentState) -> str:
    """路由决策函数：整理走图谱分析；学习跳过检索直进导师节点；否则先做本地检索。"""
    if state.get("intent") == "organize":
        return "organize_graph"
    if state.get("skip_retrieval"):
        return "learning_agent"
    return "retrieve"


def build_workflow_graph() -> StateGraph:
    """构建未编译的 LangGraph 状态图（方便单元测试传入自定义 MemorySaver 编译）。"""
    workflow = StateGraph(AgentState)

    workflow.add_node("router", router_node)
    workflow.add_node("retrieve", retrieve_node)
    workflow.add_node("learning_agent", learning_agent_node)
    workflow.add_node("tools", tool_node)
    workflow.add_node("organize_graph", organize_graph_node)
    workflow.add_node("organize_agent", organize_agent_node)

    workflow.add_edge(START, "router")
    workflow.add_conditional_edges(
        "router",
        route_after_router,
        {
            "retrieve": "retrieve",
            "learning_agent": "learning_agent",
            "organize_graph": "organize_graph",
        },
    )

    # 学习模式链路
    workflow.add_edge("retrieve", "learning_agent")
    workflow.add_conditional_edges(
        "learning_agent",
        tools_condition,
        {"tools": "tools", "__end__": END},
    )
    workflow.add_edge("tools", "learning_agent")

    # 整理模式链路（完整收口在图内）
    workflow.add_edge("organize_graph", "organize_agent")
    workflow.add_edge("organize_agent", END)

    return workflow


# ============ 6. 运行时容器（托管 Checkpointer 与 MongoClient 生命周期） ============
class AgentRuntime:
    """管理编译后的 LangGraph 应用与底层 Checkpointer 连接，支持懒加载与优雅关闭。"""

    def __init__(self) -> None:
        self._mongo_client: MongoClient | None = None
        self._compiled_app = None

    def get_app(self):
        if self._compiled_app is None:
            settings = get_settings()
            self._mongo_client = MongoClient(
                settings.MONGODB_URI,
                maxPoolSize=settings.MONGODB_MAX_POOL_SIZE,
                serverSelectionTimeoutMS=3000,
            )
            checkpointer = AsyncThreadMongoSaver(
                self._mongo_client,
                db_name=settings.MONGODB_DB_NAME,
            )
            self._compiled_app = build_workflow_graph().compile(checkpointer=checkpointer)
            logger.info("LangGraph AgentRuntime compiled with AsyncThreadMongoSaver.")
        return self._compiled_app

    def close(self) -> None:
        if self._mongo_client is not None:
            self._mongo_client.close()
            self._mongo_client = None
        self._compiled_app = None
        logger.info("AgentRuntime checkpoint connection closed cleanly.")


agent_runtime = AgentRuntime()


def get_agent_app():
    """获取全局编译后的 LangGraph 实例。"""
    return agent_runtime.get_app()


def close_agent_runtime() -> None:
    """释放 Checkpointer 占用的 MongoDB 连接（由 FastAPI lifespan 退出时调用）。"""
    agent_runtime.close()


__all__ = [
    "AgentState",
    "build_workflow_graph",
    "get_agent_app",
    "close_agent_runtime",
    "route_after_router",
    "trim_conversation_history",
]

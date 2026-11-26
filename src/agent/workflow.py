import logging
from typing import TypedDict, List, Annotated
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.mongodb import MongoDBSaver
from langgraph.prebuilt import ToolNode, tools_condition
from pymongo import MongoClient
from src.config import settings
from src.db import mongo_client
from src.retriever import advanced_retrieve
from src.tools.search import web_search
from src.graph import build_and_analyze_subgraph
from src.agent.truncator import truncate_to_max_tokens

logger = logging.getLogger(__name__)

# 1. 重构 State：引入 messages 归约器
class AgentState(TypedDict):
    messages: Annotated[List[BaseMessage], add_messages]  # 自动追加历史消息
    query: str
    selected_files: List[str]
    target_folder: str
    intent: str
    force_intent: str
    retrieved_context: str
    graph_analysis: str

# 2. 核心成本控制：历史对话滑动截断
def trim_conversation_history(messages: List[BaseMessage], max_turns: int = 5) -> List[BaseMessage]:
    """
    仅保留最近 max_turns 轮（一问一答为一轮）纯对话内容，
    剔除历史回合中沉重的庞大 RAG 检索上下文，防止 Token 爆炸。
    """
    if not messages:
        return []
    # 提取最近的交互（保留最后 max_turns * 2 条消息）
    recent_dialogue = messages[-(max_turns * 2):]
    return recent_dialogue

# 3. 客户端初始化
organize_llm = ChatOpenAI(
    model=settings.DEEPSEEK_MODEL,
    openai_api_key=settings.DEEPSEEK_API_KEY,
    openai_api_base=settings.DEEPSEEK_BASE_URL,
    temperature=0.3
)

learning_llm = ChatOpenAI(
    model=settings.QWEN38MAX_MODEL,
    openai_api_key=settings.DASHSCOPE_API_KEY,
    openai_api_base=settings.QWEN_BASE_URL,
    temperature=0.5
)

# 4. 节点实现
async def router_node(state: AgentState) -> dict:
    """结合历史会话判断最新输入意图；若用户手动指定则直接采纳"""
    # 用户明确指定模式时跳过 LLM 路由，直接采纳（省一次调用，保证行为确定）
    forced = (state.get("force_intent") or "").strip().lower()
    if forced in ("learning", "organize"):
        return {"intent": forced}

    prompt = (
        "分析用户提问意图。\n"
        "1. 如果用户针对具体概念提问、单文件答疑、延续上文对话（如'那第二个呢'），返回 'learning'。\n"
        "2. 如果用户要求总结、查漏补缺或组织全局知识，返回 'organize'。\n"
        "仅严格输出单词 'learning' 或 'organize'。"
    )
    # 提取最新一条用户输入
    latest_query = state.get("query") or (state["messages"][-1].content if state.get("messages") else "")
    target_folder = state.get("target_folder") or ""
    selected_files = state.get("selected_files") or []

    res = await organize_llm.ainvoke([
        SystemMessage(content=prompt),
        HumanMessage(content=f"选定文件夹: {target_folder}\n文件数: {len(selected_files)}\n用户最新输入: {latest_query}")
    ])
    intent = res.content.strip().lower()
    return {"intent": "learning" if "learning" in intent else "organize"}

async def retrieve_node(state: AgentState) -> dict:
    latest_query = state.get("query") or state["messages"][-1].content
    context = await advanced_retrieve(
        query=latest_query,
        selected_files=state.get("selected_files"),
        top_k_children=5
    )
    return {"retrieved_context": context}

LEARNING_SYSTEM_PROMPT = "你是一位资深的 AI 与软件工程导师。请结合本地笔记和历史问答解答学生疑问。"

learning_tools = [web_search]
learning_llm_with_tools = learning_llm.bind_tools(learning_tools)

async def learning_agent_node(state: AgentState) -> dict:
    """学习模式 ReAct 节点：模型自主决定是否调用 web_search，并生成最终回答"""
    retrieved = truncate_to_max_tokens(
        state.get("retrieved_context") or "未匹配到特定本地切片", max_tokens=15000
    )
    history = trim_conversation_history(list(state["messages"]), max_turns=5)
    messages = [
        SystemMessage(content=LEARNING_SYSTEM_PROMPT + f"\n\n【本地笔记参考】:\n{retrieved}"),
        *history,
    ]
    res = await learning_llm_with_tools.ainvoke(messages)
    return {"messages": [res]}

tool_node = ToolNode(learning_tools)

async def organize_node(state: AgentState) -> dict:
    report = await build_and_analyze_subgraph(
        folder=state.get("target_folder"),
        selected_files=state.get("selected_files")
    )
    return {"graph_analysis": report}

# 5. 构建带持久化 Checkpointer 的状态图
workflow = StateGraph(AgentState)
workflow.add_node("router", router_node)
workflow.add_node("retrieve", retrieve_node)
workflow.add_node("learning_agent", learning_agent_node)
workflow.add_node("tools", tool_node)
workflow.add_node("organize_graph", organize_node)

workflow.add_edge(START, "router")
workflow.add_conditional_edges(
    "router",
    lambda state: state["intent"],
    {"learning": "retrieve", "organize": "organize_graph"}
)
workflow.add_edge("retrieve", "learning_agent")
workflow.add_conditional_edges(
    "learning_agent",
    tools_condition,
    {"tools": "tools", "__end__": END}
)
workflow.add_edge("tools", "learning_agent")
workflow.add_edge("organize_graph", END)

# 挂载 MongoDB Checkpointer
sync_mongo_client = MongoClient(settings.MONGODB_URI)
checkpointer = MongoDBSaver(sync_mongo_client, db_name="obsidian_agent")

agent_app = workflow.compile(checkpointer=checkpointer)

__all__ = ["agent_app", "organize_llm", "learning_llm", "trim_conversation_history"]
"""
Agent 状态机中枢（LangGraph）：定义「学习 / 整理」两条模式的编排流程。

学习模式（答疑）：
    router → retrieve → learning_agent（ReAct 循环，可自主调用 web_search 工具）→ END
整理模式（知识整理/双链建议）：
    router → organize_graph → END

双模型分工：
    - learning_llm（Qwen 3.8-Max）：学习答疑 + 工具调用；
    - organize_llm（DeepSeek）：意图路由 + 整理模式推理。

状态通过 MongoDBSaver 持久化到 MongoDB，实现跨请求的会话记忆（续聊能记得上下文）。
"""
import logging
from typing import TypedDict, List, Annotated, Literal
from pydantic import BaseModel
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


# ============ 1. 状态定义 ============
class AgentState(TypedDict):
    """状态机共享状态：各节点通过读写这些字段传递数据。"""
    messages: Annotated[List[BaseMessage], add_messages]  # 对话历史（add_messages 归约器：自动追加，不覆盖）
    query: str                                            # 当前用户原始提问
    selected_files: List[str]                             # 用户选定的目标文件（可空）
    target_folder: str                                    # 用户选定的目标文件夹（可空）
    intent: str                                           # 路由结果：learning / organize
    force_intent: str                                     # 前端手动指定的模式（非空则跳过 LLM 路由）
    skip_retrieval: bool                                  # 是否跳过本地检索（直接问答）
    retrieved_context: str                                # 本地向量检索到的笔记上下文
    graph_analysis: str                                   # 整理模式的图谱拓扑简报


# ============ 2. 成本控制 ============
def trim_conversation_history(messages: List[BaseMessage], max_turns: int = 5) -> List[BaseMessage]:
    """只保留最近 max_turns 轮对话（一问一答为一轮），防止长对话把上下文撑爆。

    注意：这里只裁剪「纯对话」消息；检索到的大段 RAG 上下文挂在 retrieved_context 字段，
    不在 messages 里，因此裁剪历史不会丢检索结果。
    """
    if not messages:
        return []
    # 一轮 = 2 条消息（用户 + 助手），所以保留最后 max_turns * 2 条
    return messages[-(max_turns * 2):]


# ============ 3. 双模型客户端 ============
# organize_llm（DeepSeek）：意图路由 + 整理模式推理，temperature 低 → 输出更稳定可控
organize_llm = ChatOpenAI(
    model=settings.DEEPSEEK_MODEL,
    openai_api_key=settings.DEEPSEEK_API_KEY,
    openai_api_base=settings.DEEPSEEK_BASE_URL,
    temperature=0.3
)

# learning_llm（Qwen）：学习答疑 + 工具调用，temperature 略高 → 回答更自然
learning_llm = ChatOpenAI(
    model=settings.LEARNING_MODEL,
    openai_api_key=settings.DASHSCOPE_API_KEY,
    openai_api_base=settings.QWEN_BASE_URL,
    temperature=0.5
)


# ============ 4. 图节点实现 ============
class IntentResult(BaseModel):
    """意图路由结果：intent 只能是 learning 或 organize。"""
    intent: Literal["learning", "organize"]

async def router_node(state: AgentState) -> dict:
    """意图路由：判断用户这次是「学习提问」还是「整理知识」。

    若前端已手动指定模式（force_intent），直接采纳，跳过 LLM 调用（省一次调用 + 保证行为确定）。
    """
    forced = (state.get("force_intent") or "").strip().lower()
    if forced in ("learning", "organize"):
        return {"intent": forced}

    prompt = (
        "分析用户提问意图。\n"
        "1. 如果用户针对具体概念提问、单文件答疑、延续上文对话（如'那第二个呢'），判定为 'learning'。\n"
        "2. 如果用户要求总结、查漏补缺或组织全局知识，判定为 'organize'。"
    )
    # 取最新一条用户输入作为判断依据
    latest_query = state.get("query") or (state["messages"][-1].content if state.get("messages") else "")
    target_folder = state.get("target_folder") or ""
    selected_files = state.get("selected_files") or []

    # 用结构化输出（function_calling）：DeepSeek 不支持 JSON mode(response_format)，只支持 tools 方式
    structured_router = organize_llm.with_structured_output(IntentResult, method="function_calling")
    result = await structured_router.ainvoke([
        SystemMessage(content=prompt),
        HumanMessage(content=f"选定文件夹: {target_folder}\n文件数: {len(selected_files)}\n用户最新输入: {latest_query}")
    ])
    return {"intent": result.intent}

async def retrieve_node(state: AgentState) -> dict:
    """本地向量检索：把用户问题转成向量，在 Qdrant 里找最相关的笔记片段（这一步不是 LLM 做的）。"""
    latest_query = state.get("query") or state["messages"][-1].content
    context = await advanced_retrieve(
        query=latest_query,
        selected_files=state.get("selected_files"),
        top_k_children=5
    )
    return {"retrieved_context": context}


# 学习模式的系统提示词 + 工具绑定
LEARNING_SYSTEM_PROMPT = "你是一位资深的 AI 与软件工程导师。请结合本地笔记和历史问答解答学生疑问。"

learning_tools = [web_search]                                        # 学习模式可用的工具列表（将来可扩展）
learning_llm_with_tools = learning_llm.bind_tools(learning_tools)    # 把工具绑给 Qwen，让模型能自主调用

async def learning_agent_node(state: AgentState) -> dict:
    """学习模式 ReAct 节点：模型自主决定「直接回答」还是「先调用 web_search 再回答」。

    该节点会在 ReAct 循环里被多次调用：第一次可能返回工具调用（tool_calls），
    ToolNode 执行工具后再次进入本节点，模型结合工具结果生成最终回答。
    """
    # 只带最近 5 轮历史，避免 token 爆炸
    history = trim_conversation_history(list(state["messages"]), max_turns=5)

    # 组装系统提示：跳过检索时用纯提示词，否则追加「本地笔记参考」
    system_content = LEARNING_SYSTEM_PROMPT
    if not state.get("skip_retrieval"):
        retrieved = truncate_to_max_tokens(
            state.get("retrieved_context") or "未匹配到特定本地切片", max_tokens=15000
        )
        system_content += f"\n\n【本地笔记参考】:\n{retrieved}"

    messages = [
        SystemMessage(content=system_content),
        *history,
    ]
    res = await learning_llm_with_tools.ainvoke(messages)
    # 返回的 AIMessage 会被 add_messages 归约器追加到 messages（可能带 tool_calls）
    return {"messages": [res]}

# 工具执行节点：当模型返回 tool_calls 时，由 ToolNode 执行对应工具并把结果作为 ToolMessage 回填
tool_node = ToolNode(learning_tools)

async def organize_node(state: AgentState) -> dict:
    """整理模式节点：读知识三元组，用 NetworkX 本地算图谱拓扑（核心概念/孤岛），输出结构化简报。"""
    report = await build_and_analyze_subgraph(
        folder=state.get("target_folder"),
        selected_files=state.get("selected_files")
    )
    return {"graph_analysis": report}


# ============ 5. 构建状态图 ============
workflow = StateGraph(AgentState)

# 注册节点
workflow.add_node("router", router_node)
workflow.add_node("retrieve", retrieve_node)
workflow.add_node("learning_agent", learning_agent_node)
workflow.add_node("tools", tool_node)
workflow.add_node("organize_graph", organize_node)

# 边的编排
workflow.add_edge(START, "router")
# 路由分支：organize → 图谱分析；learning + 不检索 → 直接进学习节点；learning + 检索 → 先检索
def route_after_router(state):
    if state.get("intent") == "organize":
        return "organize_graph"
    if state.get("skip_retrieval"):
        return "learning_agent"
    return "retrieve"

workflow.add_conditional_edges(
    "router",
    route_after_router,
    {"retrieve": "retrieve", "learning_agent": "learning_agent", "organize_graph": "organize_graph"}
)
workflow.add_edge("retrieve", "learning_agent")
# ReAct 循环：模型返回工具调用 → 走 tools 执行；否则 → 结束
workflow.add_conditional_edges(
    "learning_agent",
    tools_condition,
    {"tools": "tools", "__end__": END}
)
workflow.add_edge("tools", "learning_agent")    # 工具执行完回到模型，继续生成最终回答
workflow.add_edge("organize_graph", END)


# ============ 6. 挂载 Checkpointer 并编译 ============
# MongoDB Checkpointer：把每次状态存进 MongoDB，实现跨请求的会话记忆（续聊能记得上下文）
sync_mongo_client = MongoClient(settings.MONGODB_URI)
checkpointer = MongoDBSaver(sync_mongo_client, db_name="obsidian_agent")

agent_app = workflow.compile(checkpointer=checkpointer)

__all__ = ["agent_app", "organize_llm", "learning_llm", "trim_conversation_history"]

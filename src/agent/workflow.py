from typing import TypedDict, List
from langgraph.graph import StateGraph, START, END
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage
from src.config import settings
from src.retriever import advanced_retrieve
from src.tools.search import search_web
from src.graph import build_and_analyze_subgraph

# 1. 状态定义
class AgentState(TypedDict):
    query: str
    selected_files: List[str]
    target_folder: str             # 选定的目标文件夹路径
    intent: str                    # 路由结果: "learning" 或 "organize"
    retrieved_context: str
    graph_analysis: str            # NetworkX 计算出的图拓扑分析简报
    needs_web_search: bool
    web_search_results: str
    final_answer: str

# 2. 初始化 DeepSeek 客户端
llm = ChatOpenAI(
    model=settings.DEEPSEEK_MODEL,
    openai_api_key=settings.DEEPSEEK_API_KEY,
    openai_api_base=settings.DEEPSEEK_BASE_URL,
    temperature=0.3
)

# 3. 节点实现
async def router_node(state: AgentState) -> dict:
    """判断用户意图：具体知识点提问 (learning) 还是文档库整理 (organize)"""
    prompt = (
        "分析用户的提问意图。\n"
        "1. 如果用户针对具体概念提问、请求解释、寻求代码指导或单文件求教，返回 'learning'。\n"
        "2. 如果用户指定了文件夹、要求'总结这些笔记'、'整理结构'、'找出知识盲区'、'推荐双向链接'或全局整理，返回 'organize'。\n"
        "只允许严格输出单词 'learning' 或 'organize'。"
    )
    
    selected_files = state.get("selected_files") or []
    target_folder = state.get("target_folder") or ""
    query = state.get("query", "")

    # 将 target_folder 一同告知大模型，提高路由精准度
    res = await llm.ainvoke([
        SystemMessage(content=prompt),
        HumanMessage(content=f"选定文件夹: {target_folder}\n选定文件数: {len(selected_files)}\n问题/诉求: {query}")
    ])
    intent = res.content.strip().lower()
    return {"intent": "learning" if "learning" in intent else "organize"}

async def retrieve_node(state: AgentState) -> dict:
    """学习模式：执行 Parent-Child 本地两级检索"""
    context = await advanced_retrieve(
        query=state["query"],
        selected_files=state.get("selected_files"),
        top_k_children=5
    )
    return {"retrieved_context": context}

async def evaluate_context_node(state: AgentState) -> dict:
    """学习模式：判定本地 Context 是否充足，决定是否触发联网补充"""
    prompt = (
        "评估给定的[本地笔记上下文]是否足以完整、准确地解答[用户问题]。\n"
        "如果笔记内容完全覆盖了问题，返回 'NO'。\n"
        "如果笔记没有提供相关信息、概念明显过时、或者用户明确询问最新技术/联网资料，返回 'YES'。\n"
        "只允许严格输出单词 'YES' 或 'NO'。"
    )
    res = await llm.ainvoke([
        SystemMessage(content=prompt),
        HumanMessage(content=f"问题: {state['query']}\n\n本地笔记上下文:\n{state.get('retrieved_context', '')}")
    ])
    decision = "yes" in res.content.strip().lower()
    return {"needs_web_search": decision}

async def web_search_node(state: AgentState) -> dict:
    """学习模式：调用网络搜索"""
    results = await search_web(state["query"])
    return {"web_search_results": results}

async def organize_node(state: AgentState) -> dict:
    """整理模式：执行本地 NetworkX 拓扑分析与孤岛检测"""
    report = await build_and_analyze_subgraph(
        folder=state.get("target_folder"),
        selected_files=state.get("selected_files")
    )
    return {"graph_analysis": report}

# 4. 构建 LangGraph 状态图
workflow = StateGraph(AgentState)

# 注册所有节点
workflow.add_node("router", router_node)
workflow.add_node("retrieve", retrieve_node)
workflow.add_node("evaluate_context", evaluate_context_node)
workflow.add_node("web_search", web_search_node)
workflow.add_node("organize_graph", organize_node)  # 注册整理模式图分析节点

# 起始连接
workflow.add_edge(START, "router")

# Router 核心意图分支分流
workflow.add_conditional_edges(
    "router",
    lambda state: state["intent"],
    {
        "learning": "retrieve",          # 走学习模式流
        "organize": "organize_graph"     # 走整理模式流
    }
)

# 学习模式支线
workflow.add_edge("retrieve", "evaluate_context")
workflow.add_conditional_edges(
    "evaluate_context",
    lambda state: "search" if state.get("needs_web_search") else "skip_search",
    {
        "search": "web_search",
        "skip_search": END
    }
)
workflow.add_edge("web_search", END)

# 整理模式支线：图计算完成后直接收拢至 END，交由 server.py 进行流式生成
workflow.add_edge("organize_graph", END)

agent_app = workflow.compile()
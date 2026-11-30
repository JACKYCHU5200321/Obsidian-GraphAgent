"""
FastAPI 后端服务：提供会话管理 + 核心对话（SSE 流式）接口。

对外接口：
- POST   /api/sessions：新建会话
- GET    /api/sessions：列出会话
- DELETE /api/sessions/{id}：删除会话
- GET    /api/sessions/{id}/history：拉取会话历史
- GET    /api/vault-tree：返回仓库目录树（供前端选择检索范围）
- POST   /api/chat：核心对话（SSE 流式，边生成边推送给前端）

对话接口用 astream_events 流式跑图，向推送三种事件：
- meta：意图（学习/整理），前端据此显示模式徽章；
- status：进行中状态提示（检索/思考/搜索）；
- message：答案文本（逐字流）。
"""
import uuid
import time
import json
import re
from typing import List, Optional
from fastapi import FastAPI
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage
from fastapi.middleware.cors import CORSMiddleware

from src.db import file_registry, chat_sessions
from src.agent.workflow import agent_app, organize_llm, trim_conversation_history
from src.agent.truncator import truncate_to_max_tokens

app = FastAPI(title="Obsidian RAG Agent", version="2.1.0")

# 允许前端跨域访问（本地开发前端跑在 5173 端口）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---- 请求模型 ----
class ChatRequest(BaseModel):
    session_id: str                      # 必选：会话 thread_id
    query: str
    selected_files: Optional[List[str]] = []
    target_folder: Optional[str] = None
    force_intent: Optional[str] = None   # 手动指定意图: "learning" / "organize" / None(自动路由)
    skip_retrieval: bool = False         # 是否跳过本地检索（直接问答，不注入本地笔记）

class CreateSessionRequest(BaseModel):
    title: Optional[str] = "新建知识会话"

# 系统提示词（整理模式）
ORGANIZER_SYSTEM_PROMPT = """你是一位 Obsidian 知识管理大师。请基于网络拓扑为笔记提供深度洞察与双链落地建议。"""

# 负责「流式生成答案」的图节点（将来整理模式加工具时在此扩展）
STREAM_NODES = {"learning_agent"}

# ================= 会话管理接口 =================

@app.post("/api/sessions")
async def create_session(req: CreateSessionRequest):
    """新建对话窗口，返回会话文档（含生成的 session_id）。"""
    session_id = str(uuid.uuid4())
    session_doc = {
        "_id": session_id,
        "title": req.title,
        "created_at": time.time(),
        "updated_at": time.time()
    }
    await chat_sessions.insert_one(session_doc)
    return session_doc

@app.get("/api/sessions")
async def list_sessions():
    """获取所有历史会话列表（按更新时间倒序）。"""
    cursor = chat_sessions.find({}).sort("updated_at", -1)
    sessions = await cursor.to_list(length=100)
    return sessions

@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    """删除指定会话。"""
    await chat_sessions.delete_one({"_id": session_id})
    return {"status": "success"}

@app.get("/api/sessions/{session_id}/history")
async def get_session_history(session_id: str):
    """从 LangGraph 的 Checkpointer 里拉取指定会话的全部历史消息（按 user/assistant 归类）。"""
    config = {"configurable": {"thread_id": session_id}}
    state_snapshot = await agent_app.aget_state(config)

    history = []
    if state_snapshot and state_snapshot.values.get("messages"):
        for m in state_snapshot.values["messages"]:
            # 跳过工具消息和「工具调用」消息：它们是 ReAct 循环的中间产物，不是真正的对话内容
            if isinstance(m, ToolMessage):
                continue
            if isinstance(m, AIMessage) and getattr(m, "tool_calls", None):
                continue
            history.append({
                "role": "user" if isinstance(m, HumanMessage) else "assistant",
                "content": m.content
            })
    return history

@app.get("/api/vault-tree")
async def get_vault_tree():
    """返回已同步（synced）和部分同步（partial）的文件和文件夹列表，供前端下拉框选择检索范围。"""
    cursor = file_registry.find({"sync_status": {"$in": ["synced", "partial"]}})
    docs = await cursor.to_list(length=2000)
    folders, files = set(), []
    for doc in docs:
        files.append(doc["_id"])
        folder = doc.get("folder_path", "").strip()
        if folder and folder != ".":
            folders.add(folder)
    return {"folders": sorted(list(folders)), "files": sorted(files)}

# ================= 核心对话接口 =================

@app.post("/api/chat")
async def chat_stream(request: ChatRequest):
    config = {"configurable": {"thread_id": request.session_id}}

    # 自动更新会话标题：若还是默认名（第一条消息），用前 16 个字作为会话名
    session = await chat_sessions.find_one({"_id": request.session_id})
    if session and session.get("title") == "新建知识会话":
        short_title = request.query[:16] + ("..." if len(request.query) > 16 else "")
        await chat_sessions.update_one(
            {"_id": request.session_id},
            {"$set": {"title": short_title, "updated_at": time.time()}}
        )
    else:
        await chat_sessions.update_one(
            {"_id": request.session_id},
            {"$set": {"updated_at": time.time()}}
        )

    async def event_generator():
        # 1. 组装输入：把用户提问封装为 HumanMessage，其余字段交给状态机
        inputs = {
            "messages": [HumanMessage(content=request.query)],
            "query": request.query,
            "selected_files": request.selected_files or [],
            "target_folder": request.target_folder or "",
            "force_intent": request.force_intent or "",
            "skip_retrieval": request.skip_retrieval
        }

        # 2. 用 astream_events 流式跑图：尽早拿到 intent + 流式输出学习答案
        intent = None
        meta_sent = False
        learning_streamed = False
        async for event in agent_app.astream_events(inputs, config=config, version="v2"):
            kind = event.get("event")
            node = (event.get("metadata") or {}).get("langgraph_node")

            # 状态提示：各阶段开始时发 status 事件，前端据此显示进行中状态
            if kind == "on_chain_start" and node == "retrieve":
                yield {"event": "status", "data": json.dumps({"status": "🔍 正在检索本地笔记..."})}
            if kind == "on_chat_model_start" and node == "learning_agent":
                yield {"event": "status", "data": json.dumps({"status": "🧠 正在思考..."})}
            if kind == "on_tool_start":
                yield {"event": "status", "data": json.dumps({"status": "🌐 正在联网搜索..."})}

            # ① router 完成 → 尝试拿 intent（事件结构因版本而异，失败不崩，走下方兜底）
            if kind == "on_chain_end" and node == "router" and not meta_sent:
                out = (event.get("data") or {}).get("output")
                if isinstance(out, dict):
                    intent = out.get("intent")
                elif isinstance(out, str) and out in ("learning", "organize"):
                    intent = out
                if intent:
                    meta_sent = True
                    yield {"event": "meta", "data": json.dumps({"intent": intent, "target_folder": request.target_folder})}

            # ③ retrieve 完成 → 提取检索命中的笔记，发 context 事件供右侧面板展示
            if kind == "on_chain_end" and node == "retrieve":
                out = (event.get("data") or {}).get("output")
                retrieved = ""
                if isinstance(out, dict):
                    retrieved = out.get("retrieved_context", "")
                elif isinstance(out, str):
                    retrieved = out
                sources = re.findall(r"【来源笔记: (.*?)】", retrieved or "")
                yield {"event": "context", "data": json.dumps({"sources": sources})}

            # ② 学习节点（及未来整理节点）的模型逐字流 → yield message
            if kind == "on_chat_model_stream" and node in STREAM_NODES:
                chunk = (event.get("data") or {}).get("chunk")
                text = getattr(chunk, "content", "") or ""
                if text:
                    learning_streamed = True
                    yield {"event": "message", "data": json.dumps({"text": text})}

        # 兜底：若没拿到 intent，从 checkpointer 读并补发 meta
        if intent is None:
            snap = await agent_app.aget_state(config)
            intent = (snap.values or {}).get("intent")
        if not meta_sent and intent:
            yield {"event": "meta", "data": json.dumps({"intent": intent, "target_folder": request.target_folder})}

        # 学习模式兜底：若没流到任何 token（事件结构不符），从 checkpointer 读完整答案一次性返回
        if intent == "learning" and not learning_streamed:
            snap = await agent_app.aget_state(config)
            msgs = (snap.values or {}).get("messages", [])
            if msgs:
                final_text = getattr(msgs[-1], "content", "") or ""
                if final_text:
                    yield {"event": "message", "data": json.dumps({"text": final_text})}

        # 3. 整理模式：图已跑完（graph_analysis 已生成），从 checkpointer 拿结果，再用 DeepSeek 流式生成答案
        if intent == "organize":
            snap = await agent_app.aget_state(config)
            state_values = snap.values or {}
            graph_analysis = state_values.get("graph_analysis", "")
            history_msgs = state_values.get("messages", [])
            trimmed_history = trim_conversation_history(list(history_msgs[:-1]), max_turns=5)
            safe_graph = truncate_to_max_tokens(graph_analysis or "", max_tokens=12000)
            current_prompt = (
                f"【整理目标】: {request.target_folder or '选定文件'}\n"
                f"【用户诉求】: {request.query}\n\n"
                f"{safe_graph}"
            )
            messages = [
                SystemMessage(content=ORGANIZER_SYSTEM_PROMPT),
                *trimmed_history,
                HumanMessage(content=current_prompt)
            ]
            accumulated_reply = ""
            async for chunk in organize_llm.astream(messages):
                if chunk.content:
                    accumulated_reply += chunk.content
                    yield {
                        "event": "message",
                        "data": json.dumps({"text": chunk.content})
                    }
            # 状态固化：整理模式的答案在服务端生成，需手动写回 Checkpoint
            await agent_app.aupdate_state(
                config,
                {"messages": [AIMessage(content=accumulated_reply)]}
            )

    return EventSourceResponse(event_generator())

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=True)

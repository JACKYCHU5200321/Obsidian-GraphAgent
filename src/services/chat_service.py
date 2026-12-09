"""
对话流式编排服务（src.services.chat_service）。

【Phase 3 收口后的极简形态】：
因为「整理模式」现在也已经完整收口进 LangGraph（organize_graph → organize_agent），
这里不再需要任何手动调 DeepSeek 或手动 aupdate_state 的特殊分支——
无论是学习模式还是整理模式，全部统一通过 LangGraph 的 astream_events 流式推送 SSE：
- status  : 进行中状态提示（检索 / 思考 / 联网搜索 / 图谱拓扑分析）
- meta    : 路由判定的模式（learning / organize）
- context : 本次本地检索命中的笔记来源列表
- message : 逐字流式答案片段（来自 learning_agent 或 organize_agent）
"""
import json
import logging
import re
import time
from collections.abc import AsyncGenerator
from typing import Any

from langchain_core.messages import HumanMessage

from src.core.exceptions import NotFoundError
from src.repositories.session_repo import SessionRepository
from src.schemas.chat import ChatRequest
from src.services.session_service import DEFAULT_SESSION_TITLE

logger = logging.getLogger(__name__)

# 所有负责向用户逐字输出最终答案的 LangGraph 节点
STREAM_NODES = {"learning_agent", "organize_agent"}


class ChatService:
    """核心对话服务：负责前置校验、会话标题自动更新与统一 SSE 事件流编排。"""

    def __init__(self, session_repo: SessionRepository, agent_runner: Any = None) -> None:
        self._session_repo = session_repo
        self._agent = agent_runner

    def _get_agent(self):
        """延迟获取编译后的 LangGraph 实例，方便接口测试注入 FakeAgent。"""
        if self._agent is None:
            from src.agent.workflow import get_agent_app

            self._agent = get_agent_app()
        return self._agent

    async def prepare_session(self, request: ChatRequest) -> None:
        """
        对话前置检查与元数据刷新：
        1. 若 session_id 不存在，立刻抛出 NotFoundError（返回 404）；
        2. 若会话仍为默认标题，取首条提问前 16 字作为自动标题。
        """
        session = await self._session_repo.get_by_id(request.session_id)
        if session is None:
            raise NotFoundError("Session", request.session_id)

        auto_title: str | None = None
        if session.get("title") == DEFAULT_SESSION_TITLE:
            q = request.query.strip()
            auto_title = q[:16] + ("..." if len(q) > 16 else "")

        await self._session_repo.touch(request.session_id, auto_title=auto_title)

    async def stream_chat(self, request: ChatRequest) -> AsyncGenerator[dict[str, str], None]:
        """统一驱动 LangGraph 状态机并逐条产出 SSE 事件。"""
        start_ts = time.perf_counter()
        agent_app = self._get_agent()
        config = {"configurable": {"thread_id": request.session_id}}

        inputs = {
            "messages": [HumanMessage(content=request.query)],
            "query": request.query,
            "selected_files": request.selected_files or [],
            "target_folder": request.target_folder or "",
            "force_intent": request.force_intent or "",
            "skip_retrieval": request.skip_retrieval,
        }

        intent: str | None = None
        meta_sent = False
        answer_streamed = False

        try:
            async for event in agent_app.astream_events(inputs, config=config, version="v2"):
                kind = event.get("event")
                node = (event.get("metadata") or {}).get("langgraph_node")

                # 1. 各阶段状态提示
                if kind == "on_chain_start" and node == "retrieve":
                    yield {"event": "status", "data": json.dumps({"status": "🔍 正在检索本地笔记..."})}
                elif kind == "on_chain_start" and node == "organize_graph":
                    yield {"event": "status", "data": json.dumps({"status": "🕸️ 正在分析知识图谱拓扑..."})}
                elif kind == "on_chat_model_start" and node == "learning_agent":
                    yield {"event": "status", "data": json.dumps({"status": "🧠 正在思考..."})}
                elif kind == "on_chat_model_start" and node == "organize_agent":
                    yield {"event": "status", "data": json.dumps({"status": "💭 正在深度思考并生成整理报告..."})}
                elif kind == "on_tool_start":
                    yield {"event": "status", "data": json.dumps({"status": "🌐 正在联网搜索..."})}

                # 2. 路由完成 → 尽早下发 meta 徽章
                if kind == "on_chain_end" and node == "router" and not meta_sent:
                    out = (event.get("data") or {}).get("output")
                    if isinstance(out, dict):
                        intent = out.get("intent")
                    elif isinstance(out, str) and out in ("learning", "organize"):
                        intent = out
                    if intent:
                        meta_sent = True
                        yield {
                            "event": "meta",
                            "data": json.dumps({"intent": intent, "target_folder": request.target_folder}),
                        }

                # 3. 检索完成（学习模式）或图谱分析完成（整理模式）→ 下发命中的来源笔记给右侧上下文卡片
                if kind == "on_chain_end" and node == "retrieve":
                    out = (event.get("data") or {}).get("output")
                    retrieved = out.get("retrieved_context", "") if isinstance(out, dict) else (out or "")
                    sources = list(dict.fromkeys(re.findall(r"【来源笔记: (.*?)】", str(retrieved))))
                    yield {"event": "context", "data": json.dumps({"sources": sources})}
                elif kind == "on_chain_end" and node == "organize_graph":
                    out = (event.get("data") or {}).get("output")
                    report = out.get("graph_analysis", "") if isinstance(out, dict) else (out or "")
                    sources = list(dict.fromkeys(re.findall(r"\(来源: (.*?)\)", str(report))))
                    yield {"event": "context", "data": json.dumps({"sources": sources})}

                # 4. 学习节点 & 整理节点统一逐字流式输出
                if kind == "on_chat_model_stream" and node in STREAM_NODES:
                    chunk = (event.get("data") or {}).get("chunk")
                    text = getattr(chunk, "content", "") or ""
                    if text:
                        answer_streamed = True
                        yield {"event": "message", "data": json.dumps({"text": text})}

            # 兜底：若未在事件流中拿到 meta 或完整文本，则从 Checkpointer 补发
            if intent is None or not answer_streamed:
                snap = await agent_app.aget_state(config)
                values = snap.values or {}
                if intent is None:
                    intent = values.get("intent")
                if not meta_sent and intent:
                    yield {
                        "event": "meta",
                        "data": json.dumps({"intent": intent, "target_folder": request.target_folder}),
                    }
                if not answer_streamed:
                    msgs = values.get("messages", [])
                    if msgs:
                        final_text = getattr(msgs[-1], "content", "") or ""
                        if final_text:
                            yield {"event": "message", "data": json.dumps({"text": final_text})}

            elapsed = time.perf_counter() - start_ts
            logger.info(
                "Chat stream completed (session=%s, intent=%s, elapsed=%.2fs)",
                request.session_id,
                intent,
                elapsed,
            )

        except Exception as exc:
            logger.exception("Chat stream failed for session %s: %s", request.session_id, exc)
            yield {
                "event": "message",
                "data": json.dumps({"text": f"\n\n⚠️ 本次生成中断：{exc}"}),
            }

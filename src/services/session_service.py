"""
会话管理业务服务（src.services.session_service）。

职责：
1. 负责会话的完整 CRUD（创建、分页列表、重命名、级联删除）；
2. 负责校验 session_id 是否存在（不存在统一抛出 NotFoundError → 404）；
3. 负责从 LangGraph Checkpointer 读取并清洗对话历史（过滤掉工具调用中间消息）。
"""
import logging
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.core.exceptions import NotFoundError, ValidationError
from src.repositories.session_repo import SessionRepository
from src.schemas.session import (
    DeleteSessionResponse,
    HistoryMessage,
    SessionResponse,
)

logger = logging.getLogger(__name__)

DEFAULT_SESSION_TITLE = "新建知识会话"


class SessionService:
    """会话管理服务，通过构造函数注入 Repository 与 Agent 实例（方便单元测试 Mock）。"""

    def __init__(self, repo: SessionRepository, agent_runner: Any = None) -> None:
        self._repo = repo
        self._agent = agent_runner

    def _get_agent(self):
        """延迟获取 LangGraph 编译后的应用实例，避免模块导入时触发不必要的初始化。"""
        if self._agent is None:
            from src.agent.workflow import get_agent_app

            self._agent = get_agent_app()
        return self._agent

    async def create_session(self, title: str = DEFAULT_SESSION_TITLE) -> SessionResponse:
        """创建新会话。"""
        clean_title = title.strip()
        if not clean_title:
            raise ValidationError("会话标题不能为空白字符")
        doc = await self._repo.create(title=clean_title)
        logger.info("Created session %s (title=%s)", doc["_id"], clean_title)
        return SessionResponse.model_validate(doc)

    async def list_sessions(self, *, limit: int = 50, offset: int = 0) -> list[SessionResponse]:
        """按最近活跃时间倒序分页获取会话列表。"""
        docs = await self._repo.list_sessions(limit=limit, offset=offset)
        return [SessionResponse.model_validate(d) for d in docs]

    async def rename_session(self, session_id: str, new_title: str) -> SessionResponse:
        """重命名指定会话；若会话不存在抛出 NotFoundError。"""
        clean_title = new_title.strip()
        if not clean_title:
            raise ValidationError("会话标题不能为空白字符")

        updated = await self._repo.update_title(session_id, clean_title)
        if updated is None:
            raise NotFoundError("Session", session_id)

        logger.info("Renamed session %s -> %s", session_id, clean_title)
        return SessionResponse.model_validate(updated)

    async def delete_session(self, session_id: str) -> DeleteSessionResponse:
        """删除指定会话并级联清理 LangGraph checkpoint；若会话不存在抛出 NotFoundError。"""
        deleted, cleaned_cp = await self._repo.delete_with_checkpoints(session_id)
        if not deleted:
            raise NotFoundError("Session", session_id)

        logger.info("Deleted session %s (cleaned %d checkpoints)", session_id, cleaned_cp)
        return DeleteSessionResponse(
            deleted_session_id=session_id,
            cleaned_checkpoints=cleaned_cp,
        )

    async def get_session_history(self, session_id: str) -> list[HistoryMessage]:
        """获取指定会话的对话历史；先确认会话存在，再过滤掉 ReAct 工具调用的中间产物。"""
        session = await self._repo.get_by_id(session_id)
        if session is None:
            raise NotFoundError("Session", session_id)

        agent = self._get_agent()
        config = {"configurable": {"thread_id": session_id}}
        state_snapshot = await agent.aget_state(config)

        history: list[HistoryMessage] = []
        if state_snapshot and state_snapshot.values.get("messages"):
            for msg in state_snapshot.values["messages"]:
                # 跳过工具返回消息和「模型发起工具调用」消息，前端只展示真正的问答内容
                if isinstance(msg, ToolMessage):
                    continue
                if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
                    continue
                history.append(
                    HistoryMessage(
                        role="user" if isinstance(msg, HumanMessage) else "assistant",
                        content=str(msg.content),
                    )
                )
        return history

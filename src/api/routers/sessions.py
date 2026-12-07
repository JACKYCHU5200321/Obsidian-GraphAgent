"""
会话管理 CRUD 路由（src.api.routers.sessions）。

对外接口：
- POST   /api/sessions              : 新建会话（返回 201 Created）
- GET    /api/sessions              : 分页列出会话（按更新时间倒序）
- PATCH  /api/sessions/{session_id} : 重命名会话（不存在返回 404）
- DELETE /api/sessions/{session_id} : 删除会话并级联清理 LangGraph checkpoint（不存在返回 404）
- GET    /api/sessions/{session_id}/history : 获取会话对话历史（不存在返回 404）
"""
from fastapi import APIRouter, Depends, Query, status

from src.api.deps import get_session_service
from src.schemas.session import (
    CreateSessionRequest,
    DeleteSessionResponse,
    HistoryMessage,
    SessionResponse,
    UpdateSessionRequest,
)
from src.services.session_service import SessionService

router = APIRouter(prefix="/api/sessions", tags=["Sessions"])


@router.post(
    "",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="新建知识会话",
)
async def create_session(
    req: CreateSessionRequest,
    service: SessionService = Depends(get_session_service),
) -> SessionResponse:
    return await service.create_session(title=req.title)


@router.get("", response_model=list[SessionResponse], summary="分页获取历史会话列表")
async def list_sessions(
    limit: int = Query(default=50, ge=1, le=200, description="单页返回条数"),
    offset: int = Query(default=0, ge=0, description="偏移量"),
    service: SessionService = Depends(get_session_service),
) -> list[SessionResponse]:
    return await service.list_sessions(limit=limit, offset=offset)


@router.patch("/{session_id}", response_model=SessionResponse, summary="重命名会话")
async def rename_session(
    session_id: str,
    req: UpdateSessionRequest,
    service: SessionService = Depends(get_session_service),
) -> SessionResponse:
    return await service.rename_session(session_id=session_id, new_title=req.title)


@router.delete("/{session_id}", response_model=DeleteSessionResponse, summary="删除会话（含级联清理记忆）")
async def delete_session(
    session_id: str,
    service: SessionService = Depends(get_session_service),
) -> DeleteSessionResponse:
    return await service.delete_session(session_id=session_id)


@router.get("/{session_id}/history", response_model=list[HistoryMessage], summary="拉取会话对话历史")
async def get_session_history(
    session_id: str,
    service: SessionService = Depends(get_session_service),
) -> list[HistoryMessage]:
    return await service.get_session_history(session_id=session_id)

"""
核心对话 SSE 路由（src.api.routers.chat）。

对外接口：
- POST /api/chat : 先校验 session_id 存在性（不存在直接返回 404 JSON，不进入流式），
                   校验通过后返回 SSE 事件流，逐字推送答案。
"""
from fastapi import APIRouter, Depends
from sse_starlette.sse import EventSourceResponse

from src.api.deps import get_chat_service
from src.schemas.chat import ChatRequest
from src.services.chat_service import ChatService

router = APIRouter(prefix="/api", tags=["Chat"])


@router.post("/chat", summary="核心对话接口（SSE 流式输出）")
async def chat_stream(
    request: ChatRequest,
    service: ChatService = Depends(get_chat_service),
) -> EventSourceResponse:
    # 1. 先同步做前置校验与会话标题更新（若 session_id 不存在，这里会直接抛 404，前端立刻感知）
    await service.prepare_session(request)
    # 2. 校验通过后，开启 SSE 流式推送
    return EventSourceResponse(service.stream_chat(request))

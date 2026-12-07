"""
核心对话接口（POST /api/chat）的数据契约（src.schemas.chat）。
"""
from typing import Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """前端发起流式对话时的请求参数。"""

    session_id: str = Field(..., min_length=1, description="必选：所属会话 ID（对应 LangGraph thread_id）")
    query: str = Field(..., min_length=1, description="用户的提问内容")
    selected_files: list[str] = Field(default_factory=list, description="限定的目标笔记相对路径列表")
    target_folder: str | None = Field(default=None, description="限定的目标文件夹路径")
    force_intent: Literal["learning", "organize"] | None = Field(
        default=None,
        description="手动指定模式：learning（学习）/ organize（整理）/ None（自动路由）",
    )
    skip_retrieval: bool = Field(
        default=False,
        description="是否跳过本地知识库检索（直接问答，不注入本地笔记）",
    )

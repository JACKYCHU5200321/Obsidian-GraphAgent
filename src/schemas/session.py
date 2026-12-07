"""
会话管理（Session CRUD）数据契约（src.schemas.session）。

注意字段别名设计：
- MongoDB 主键是 "_id"，旧前端也读取 session._id；
- 这里通过 alias="_id" + populate_by_name=True，既满足 Python 代码用 session.id 的习惯，
  又在 JSON 序列化时兼容前端的 "_id" 字段，做到零破坏升级。
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CreateSessionRequest(BaseModel):
    """POST /api/sessions 新建会话请求体。"""

    title: str = Field(
        default="新建知识会话",
        min_length=1,
        max_length=100,
        description="会话标题（1~100 字符）",
    )


class UpdateSessionRequest(BaseModel):
    """PATCH /api/sessions/{session_id} 重命名会话请求体。"""

    title: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="新的会话标题（1~100 字符）",
    )


class SessionResponse(BaseModel):
    """单个会话的返回结构。"""

    id: str = Field(..., alias="_id", description="会话唯一 ID（UUID）")
    title: str = Field(..., description="会话标题")
    created_at: float = Field(..., description="创建时间戳（秒）")
    updated_at: float = Field(..., description="最后更新时间戳（秒）")

    model_config = ConfigDict(populate_by_name=True)


class DeleteSessionResponse(BaseModel):
    """DELETE /api/sessions/{session_id} 删除结果。"""

    status: Literal["success"] = "success"
    deleted_session_id: str = Field(..., description="被删除的会话 ID")
    cleaned_checkpoints: int = Field(default=0, description="级联清理的 LangGraph 历史快照条数")


class HistoryMessage(BaseModel):
    """会话历史中的单条对话消息。"""

    role: Literal["user", "assistant"] = Field(..., description="角色：用户或助手")
    content: str = Field(..., description="消息正文")

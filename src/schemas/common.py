"""
通用响应、错误体与健康检查数据模型（src.schemas.common）。
"""
from typing import Any

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """统一错误响应体结构：前端只需按固定字段解析，不用猜每种报错长什么样。"""

    code: str = Field(..., description="机器可读的错误码，如 NOT_FOUND / VALIDATION_ERROR")
    message: str = Field(..., description="人类可读的错误提示")
    details: dict[str, Any] = Field(default_factory=dict, description="附加排错上下文")
    request_id: str = Field(default="-", description="本次请求的追踪 ID，可与日志一一对应")


class ErrorResponse(BaseModel):
    """全局异常处理器返回的最外层包装。"""

    error: ErrorDetail


class DependencyHealth(BaseModel):
    """单个底层依赖（MongoDB / Qdrant）的健康状态。"""

    ok: bool = Field(..., description="是否连通正常")
    error: str | None = Field(default=None, description="异常时的错误信息")


class HealthResponse(BaseModel):
    """GET /api/health 接口的返回结构。"""

    status: str = Field(..., description="整体状态：ok（全部正常）或 degraded（部分依赖异常）")
    version: str = Field(..., description="服务版本号")
    dependencies: dict[str, DependencyHealth] = Field(..., description="各底层依赖探测结果")

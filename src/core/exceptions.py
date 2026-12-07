"""
统一业务异常体系（src.core.exceptions）。

【为什么企业项目要自定义异常类，而不是直接抛 Exception 或在 Service 里直接抛 HTTPException？】
1. 分层解耦：Service 层和 Repository 层不应该知道「HTTP 状态码 404/400」这种 Web 细节
   （因为同一个 Service 将来可能被 CLI 脚本、定时任务或 FastAPI 共同调用）；
2. 错误格式统一：所有业务异常都继承自 AppError，携带机器可读的 error_code、人类可读的 message
   以及建议的 HTTP status_code，由最外层的 FastAPI 全局异常处理器统一转成标准 JSON 返回给前端。
"""
from typing import Any


class AppError(Exception):
    """所有 CogniDuo 业务异常的基类。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "INTERNAL_ERROR",
        status_code: int = 500,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


class NotFoundError(AppError):
    """资源不存在异常（例如查询或删除了一个不存在的 session_id）。"""

    def __init__(self, resource: str, identifier: str) -> None:
        super().__init__(
            message=f"{resource} 不存在: {identifier}",
            code="NOT_FOUND",
            status_code=404,
            details={"resource": resource, "id": identifier},
        )


class ValidationError(AppError):
    """业务参数校验失败异常（例如会话标题为空或超长、不支持的意图类型）。"""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message=message,
            code="VALIDATION_ERROR",
            status_code=422,
            details=details,
        )


class ExternalServiceError(AppError):
    """外部依赖服务异常（例如 DashScope、DeepSeek、Tavily 接口失败或超时）。"""

    def __init__(self, service: str, message: str) -> None:
        super().__init__(
            message=f"外部服务 [{service}] 调用失败: {message}",
            code="EXTERNAL_SERVICE_ERROR",
            status_code=502,
            details={"service": service},
        )


class DatabaseError(AppError):
    """数据库读写或连接异常（MongoDB / Qdrant 不可用时抛出）。"""

    def __init__(self, backend: str, message: str) -> None:
        super().__init__(
            message=f"数据库 [{backend}] 操作失败: {message}",
            code="DATABASE_ERROR",
            status_code=503,
            details={"backend": backend},
        )

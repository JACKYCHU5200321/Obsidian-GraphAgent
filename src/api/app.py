"""
FastAPI 应用工厂（src.api.app）。

【为什么企业项目用 create_app() 工厂函数，而不是把所有初始化散写在文件顶层？】
1. 优雅启停（lifespan）：启动时初始化日志与数据库索引，退出时自动关闭数据库连接池释放内存；
2. 横切关注点集中治理：请求追踪（X-Request-ID）、CORS 白名单、统一异常转 JSON 都在这里一次配齐；
3. 测试友好：单元测试可以调用 create_app(enable_lifespan=False) 创建一个干净的应用实例，不连真实数据库。
"""
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.api.routers import chat, health, sessions, vault
from src.core.config import Settings, get_settings
from src.core.database import db_manager
from src.core.exceptions import AppError
from src.core.logging import request_id_ctx, setup_logging
from src.schemas.common import ErrorDetail, ErrorResponse

logger = logging.getLogger(__name__)


def create_app(*, settings: Settings | None = None, enable_lifespan: bool = True) -> FastAPI:
    """构建并返回配置完整的 FastAPI 实例。"""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # ---- 启动阶段 ----
        setup_logging(log_level=cfg.LOG_LEVEL, log_dir=cfg.log_path, log_filename="server.log")
        logger.info("CogniDuo API server starting up...")
        try:
            await db_manager.init_indexes()
        except Exception as exc:
            # 数据库暂时未启动时仅记录警告，让服务仍能起来并通过 /api/health 汇报 degraded 状态
            logger.warning("Database init_indexes skipped on startup: %s", exc)
        yield
        # ---- 关闭阶段 ----
        from src.agent.workflow import close_agent_runtime

        close_agent_runtime()
        await db_manager.close()
        logger.info("CogniDuo API server shut down cleanly.")

    app = FastAPI(
        title="CogniDuo API",
        description="Obsidian 双屏学习与知识整理 AI Agent 后端服务",
        version="2.2.0",
        lifespan=lifespan if enable_lifespan else None,
    )

    # 1. 规范化 CORS：使用配置白名单（不再把 allow_origins=["*"] 与 allow_credentials=True 混用）
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 2. 请求追踪中间件：给每个 HTTP 请求分配唯一 request_id，写入日志上下文并在响应头回传
    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        token = request_id_ctx.set(req_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            elapsed_ms = (time.perf_counter() - start) * 1000
            logger.info(
                "%s %s -> %d (%.1fms)",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
            return response
        finally:
            request_id_ctx.reset(token)

    # 3. 全局异常处理器：把 AppError 业务异常统一转成规范 ErrorResponse JSON
    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        body = ErrorResponse(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                details=exc.details,
                request_id=request_id_ctx.get(),
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    # 4. 兜底异常处理器：捕获未预期的系统崩溃，记录完整堆栈但不把内部敏感堆栈暴露给前端
    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception: %s", exc)
        body = ErrorResponse(
            error=ErrorDetail(
                code="INTERNAL_SERVER_ERROR",
                message="服务器内部错误，请查看服务端日志或稍后重试。",
                request_id=request_id_ctx.get(),
            )
        )
        return JSONResponse(status_code=500, content=body.model_dump())

    # 5. 注册各领域路由
    app.include_router(health.router)
    app.include_router(sessions.router)
    app.include_router(vault.router)
    app.include_router(chat.router)

    return app

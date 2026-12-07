"""
CogniDuo FastAPI 服务启动入口（薄入口）。

【为什么这个文件现在只有不到 20 行？】
经过 Phase 2 分层重构后，所有路由、业务逻辑、数据库操作和异常处理都已拆分到：
- src/api/          : FastAPI 应用工厂与 HTTP 路由
- src/services/     : 业务编排（会话、目录树、SSE 对话）
- src/repositories/ : MongoDB 与 Qdrant 数据访问
- src/schemas/      : 请求与响应 Pydantic 契约

本文件只保留「创建 app 实例 + uvicorn 启动」，完全兼容你原来的启动方式：
    python server.py
"""
from src.api.app import create_app

app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=True)

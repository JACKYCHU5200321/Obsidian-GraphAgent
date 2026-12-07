"""
健康检查路由（src.api.routers.health）。

对外接口：
- GET /api/health：实时探测 MongoDB 和 Qdrant 连通性。
  全部正常返回 HTTP 200（status="ok"）；任意一个挂了返回 HTTP 503（status="degraded"）。
"""
from fastapi import APIRouter, Depends, Response, status

from src.api.deps import get_db_manager
from src.core.database import DatabaseManager
from src.schemas.common import DependencyHealth, HealthResponse

router = APIRouter(prefix="/api", tags=["System"])


@router.get("/health", response_model=HealthResponse, summary="系统与数据库健康检查")
async def health_check(
    response: Response,
    manager: DatabaseManager = Depends(get_db_manager),
) -> HealthResponse:
    """检查后端及 MongoDB / Qdrant 依赖是否就绪。"""
    raw = await manager.ping()
    deps = {
        name: DependencyHealth(ok=info["ok"], error=info["error"])
        for name, info in raw.items()
    }
    all_ok = all(d.ok for d in deps.values())
    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if all_ok else "degraded",
        version="2.2.0",
        dependencies=deps,
    )

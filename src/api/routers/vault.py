"""
知识库目录与同步状态路由（src.api.routers.vault）。

对外接口：
- GET /api/vault-tree   : 返回已索引的文件夹与文件列表（供前端选择检索范围）
- GET /api/vault/status : 返回全库文件同步统计与 error/partial 异常清单
"""
from fastapi import APIRouter, Depends

from src.api.deps import get_vault_service
from src.schemas.vault import VaultStatusResponse, VaultTreeResponse
from src.services.vault_service import VaultService

router = APIRouter(prefix="/api", tags=["Vault"])


@router.get("/vault-tree", response_model=VaultTreeResponse, summary="获取已索引笔记目录树")
async def get_vault_tree(service: VaultService = Depends(get_vault_service)) -> VaultTreeResponse:
    return await service.get_vault_tree()


@router.get("/vault/status", response_model=VaultStatusResponse, summary="获取知识库同步健康总览")
async def get_vault_status(service: VaultService = Depends(get_vault_service)) -> VaultStatusResponse:
    return await service.get_vault_status()

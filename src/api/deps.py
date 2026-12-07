"""
FastAPI 依赖注入装配层（src.api.deps）。

【为什么要用 Depends 而不是在路由文件里直接 new 对象？】
企业开发最看重「可测试性」和「低耦合」：
- 正常运行时，FastAPI 自动把真实 DatabaseManager → Repository → Service 装配好注入路由；
- 跑自动化集成测试时，只需用 app.dependency_overrides 替换这里的依赖函数，
  就能把真数据库无缝换成内存假数据（Mock），测试 1 秒跑完、零外部副作用。
"""
from fastapi import Depends

from src.core.database import DatabaseManager, db_manager
from src.repositories.file_repo import FileRepository
from src.repositories.session_repo import SessionRepository
from src.services.chat_service import ChatService
from src.services.session_service import SessionService
from src.services.vault_service import VaultService


def get_db_manager() -> DatabaseManager:
    """提供全局数据库管理器实例。"""
    return db_manager


def get_session_repo(manager: DatabaseManager = Depends(get_db_manager)) -> SessionRepository:
    """装配会话仓储。"""
    return SessionRepository(manager=manager)


def get_file_repo(manager: DatabaseManager = Depends(get_db_manager)) -> FileRepository:
    """装配文件注册表仓储。"""
    return FileRepository(manager=manager)


def get_session_service(repo: SessionRepository = Depends(get_session_repo)) -> SessionService:
    """装配会话管理服务。"""
    return SessionService(repo=repo)


def get_vault_service(repo: FileRepository = Depends(get_file_repo)) -> VaultService:
    """装配知识库查询服务。"""
    return VaultService(file_repo=repo)


def get_chat_service(repo: SessionRepository = Depends(get_session_repo)) -> ChatService:
    """装配流式对话服务。"""
    return ChatService(session_repo=repo)

"""
数据库连接生命周期管理模块（src.core.database）。

【相比旧版 src/db.py 的工程化升级】：
1. 延迟初始化与优雅关闭：不再在 import 时立刻建立隐式全局连接，而是通过 DatabaseManager
   统一管理 connect() / init_indexes() / ping() / close()，配合 FastAPI lifespan 优雅启停；
2. 内存控制：为 MongoDB 客户端显式配置 maxPoolSize，防止并发高时创建过多连接占用内存；
3. 健康检查（ping）：为 /api/health 接口提供 MongoDB 与 Qdrant 实时连通性探测；
4. 补齐 Qdrant 的 folder_path 索引：为 Phase 3 修复「学习模式按文件夹检索」做好底层索引准备。
"""
import logging
from typing import Any

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorCollection, AsyncIOMotorDatabase
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Distance, VectorParams

from src.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    """统一管理 MongoDB 与 Qdrant 异步连接池的容器类。"""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._mongo_client: AsyncIOMotorClient | None = None
        self._qdrant_client: AsyncQdrantClient | None = None

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def mongo_client(self) -> AsyncIOMotorClient:
        """懒加载 MongoDB 异步客户端（限制连接池大小，控制内存占用）。"""
        if self._mongo_client is None:
            self._mongo_client = AsyncIOMotorClient(
                self._settings.MONGODB_URI,
                maxPoolSize=self._settings.MONGODB_MAX_POOL_SIZE,
                serverSelectionTimeoutMS=3000,  # 连接探测最多等 3 秒，避免接口长时间卡死
            )
        return self._mongo_client

    @property
    def db(self) -> AsyncIOMotorDatabase:
        """返回业务主数据库对象（默认 obsidian_agent）。"""
        return self.mongo_client[self._settings.MONGODB_DB_NAME]

    @property
    def qdrant_client(self) -> AsyncQdrantClient:
        """懒加载 Qdrant 异步向量库客户端。"""
        if self._qdrant_client is None:
            self._qdrant_client = AsyncQdrantClient(url=self._settings.QDRANT_URL, timeout=10)
        return self._qdrant_client

    # ---- 各业务集合快捷属性（供 Repository 层使用） ----

    @property
    def file_registry(self) -> AsyncIOMotorCollection:
        """文件同步状态注册表。"""
        return self.db["file_registry"]

    @property
    def document_parents(self) -> AsyncIOMotorCollection:
        """父子检索中的父块原文表。"""
        return self.db["document_parents"]

    @property
    def knowledge_edges(self) -> AsyncIOMotorCollection:
        """GraphRAG 知识三元组边表。"""
        return self.db["knowledge_edges"]

    @property
    def chat_sessions(self) -> AsyncIOMotorCollection:
        """前端对话窗口元数据表（标题、创建/更新时间）。"""
        return self.db["chat_sessions"]

    @property
    def collection_name(self) -> str:
        """Qdrant 向量集合名称。"""
        return self._settings.QDRANT_COLLECTION_NAME

    async def init_indexes(self) -> None:
        """
        幂等初始化：确保 Qdrant 集合与 payload 索引、MongoDB 业务索引全部就绪。
        每次服务启动时调用一次即可，重复调用安全无副作用。
        """
        # 1. Qdrant 集合与过滤索引
        collections = await self.qdrant_client.get_collections()
        existing_names = {c.name for c in collections.collections}

        if self.collection_name not in existing_names:
            logger.info("Creating Qdrant collection: %s", self.collection_name)
            await self.qdrant_client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(
                    size=self._settings.EMBEDDING_DIMENSION,
                    distance=Distance.COSINE,
                ),
            )

        # 幂等创建 payload 索引：支持按单文件（source_file）和按文件夹（folder_path）高效过滤检索
        for field_name in ("source_file", "folder_path"):
            await self.qdrant_client.create_payload_index(
                collection_name=self.collection_name,
                field_name=field_name,
                field_schema="keyword",
            )

        # 2. MongoDB 索引
        await self.document_parents.create_index("parent_id", unique=True)
        await self.document_parents.create_index("source_file")
        await self.knowledge_edges.create_index("from_file")
        await self.knowledge_edges.create_index("folder")
        await self.knowledge_edges.create_index([("source_node", 1), ("target_node", 1)])
        await self.chat_sessions.create_index("updated_at")
        await self.file_registry.create_index("sync_status")

        logger.info("Database collections and indexes initialized successfully.")

    async def ping(self) -> dict[str, Any]:
        """
        健康检查：分别探测 MongoDB 和 Qdrant 是否在线。
        返回结构可直接给 GET /api/health 接口使用。
        """
        status: dict[str, Any] = {
            "mongodb": {"ok": False, "error": None},
            "qdrant": {"ok": False, "error": None},
        }

        try:
            await self.mongo_client.admin.command("ping")
            status["mongodb"]["ok"] = True
        except Exception as exc:
            status["mongodb"]["error"] = str(exc)

        try:
            await self.qdrant_client.get_collections()
            status["qdrant"]["ok"] = True
        except Exception as exc:
            status["qdrant"]["error"] = str(exc)

        return status

    async def close(self) -> None:
        """优雅关闭所有数据库连接，释放网络套接字与内存资源。"""
        if self._qdrant_client is not None:
            await self._qdrant_client.close()
            self._qdrant_client = None
        if self._mongo_client is not None:
            self._mongo_client.close()
            self._mongo_client = None
        logger.info("Database connections closed cleanly.")


# 默认全局管理器实例（应用运行时使用；单元测试可直接传入 mock 对象替换）
db_manager = DatabaseManager()

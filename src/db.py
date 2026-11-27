"""
数据库连接层：MongoDB（Motor 异步客户端）+ Qdrant（向量库）。

MongoDB 里的集合：
- file_registry：文件注册表，记录每个笔记的同步状态（synced/processing/ignored/error）和 mtime；
- document_parents：父块原文（父子检索里的「大片段」）；
- knowledge_edges：知识三元组（GraphRAG 的边）；
- chat_sessions：会话元数据（标题、创建/更新时间）。

Qdrant 里的集合：
- obsidian_chunks：子块向量（父子检索里的「小片段」），1024 维、余弦距离。
"""
from motor.motor_asyncio import AsyncIOMotorClient
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import VectorParams, Distance
from src.config import settings
import logging

logger = logging.getLogger(__name__)

# MongoDB 异步客户端与各集合
mongo_client = AsyncIOMotorClient(settings.MONGODB_URI)
db = mongo_client["obsidian_agent"]
file_registry = db["file_registry"]        # 文件同步状态表
document_parents = db["document_parents"]   # 父块原文
knowledge_edges = db["knowledge_edges"]     # 知识三元组
chat_sessions = db["chat_sessions"]         # 会话元数据（标题、创建时间等）

# Qdrant 向量库客户端与集合名
qdrant_client = AsyncQdrantClient(url=settings.QDRANT_URL)
COLLECTION_NAME = "obsidian_chunks"

async def init_databases():
    """初始化：确保 Qdrant 集合存在、建好 payload 索引和 MongoDB 索引。幂等，可重复调用。"""
    # 若 Qdrant 集合不存在则创建（1024 维向量 + 余弦距离）
    collections = await qdrant_client.get_collections()
    existing_names = [c.name for c in collections.collections]

    if COLLECTION_NAME not in existing_names:
        logger.info(f"Creating Qdrant collection: {COLLECTION_NAME}")
        await qdrant_client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=1024, distance=Distance.COSINE)
        )
        # 为 source_file 字段建索引，支持「按文件高效删除」和「按文件过滤检索」
        await qdrant_client.create_payload_index(
            collection_name=COLLECTION_NAME,
            field_name="source_file",
            field_schema="keyword"
        )

    # MongoDB 索引：加速按文件/文件夹/实体对查询，以及会话按时间排序
    await knowledge_edges.create_index("from_file")
    await knowledge_edges.create_index("folder")
    await knowledge_edges.create_index([("source_node", 1), ("target_node", 1)])
    await chat_sessions.create_index("updated_at")
    logger.info("Database connections, collections, and graph indexes initialized.")

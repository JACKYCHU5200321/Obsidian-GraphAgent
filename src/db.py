from motor.motor_asyncio import AsyncIOMotorClient
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import VectorParams, Distance
from src.config import settings
import logging

logger = logging.getLogger(__name__)

mongo_client = AsyncIOMotorClient(settings.MONGODB_URI)
db = mongo_client["obsidian_agent"]
file_registry = db["file_registry"]
document_parents = db["document_parents"]
knowledge_edges = db["knowledge_edges"]
chat_sessions = db["chat_sessions"]  # 管理用户会话元数据（标题、创建时间等）

qdrant_client = AsyncQdrantClient(url=settings.QDRANT_URL)
COLLECTION_NAME = "obsidian_chunks"

async def init_databases():
    """确保 Qdrant Collection 存在并初始化索引"""
    collections = await qdrant_client.get_collections()
    existing_names = [c.name for c in collections.collections]
    
    if COLLECTION_NAME not in existing_names:
        logger.info(f"Creating Qdrant collection: {COLLECTION_NAME}")
        await qdrant_client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=1024, distance=Distance.COSINE)
        )
        # 为 source_file 字段建索引，支持高效按文件删除
        await qdrant_client.create_payload_index(
            collection_name=COLLECTION_NAME,
            field_name="source_file",
            field_schema="keyword"
        )
    await knowledge_edges.create_index("from_file")
    await knowledge_edges.create_index("folder")
    await knowledge_edges.create_index([("source_node", 1), ("target_node", 1)])
    await chat_sessions.create_index("updated_at")
    logger.info("Database connections, collections, and graph indexes initialized.")
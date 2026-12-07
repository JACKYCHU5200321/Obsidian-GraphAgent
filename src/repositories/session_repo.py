"""
会话数据仓储（src.repositories.session_repo）。

职责：
1. 管理 MongoDB 的 chat_sessions 集合（增、查、分页列举、重命名、更新时间戳、删除）；
2. 删除会话时，同步级联清理 LangGraph Checkpointer 在 MongoDB 中留下的
   checkpoints 与 checkpoint_writes 记录，彻底杜绝「删了会话却残留大量聊天记忆」的孤儿数据。
"""
import time
import uuid
from typing import Any

from src.core.database import DatabaseManager, db_manager


class SessionRepository:
    """封装 chat_sessions 及关联 LangGraph checkpoint 集合的数据访问。"""

    def __init__(self, manager: DatabaseManager = db_manager) -> None:
        self._db_manager = manager

    @property
    def _collection(self):
        return self._db_manager.chat_sessions

    async def create(self, title: str) -> dict[str, Any]:
        """新建一条会话记录并返回完整文档。"""
        now = time.time()
        doc = {
            "_id": str(uuid.uuid4()),
            "title": title,
            "created_at": now,
            "updated_at": now,
        }
        await self._collection.insert_one(doc)
        return doc

    async def get_by_id(self, session_id: str) -> dict[str, Any] | None:
        """按 session_id 查询单个会话；不存在返回 None。"""
        return await self._collection.find_one({"_id": session_id})

    async def list_sessions(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """按最后更新时间倒序分页返回会话列表。"""
        cursor = self._collection.find({}).sort("updated_at", -1).skip(offset).limit(limit)
        return await cursor.to_list(length=limit)

    async def update_title(self, session_id: str, title: str) -> dict[str, Any] | None:
        """修改会话标题并刷新 updated_at；若会话不存在返回 None。"""
        result = await self._collection.update_one(
            {"_id": session_id},
            {"$set": {"title": title, "updated_at": time.time()}},
        )
        if result.matched_count == 0:
            return None
        return await self.get_by_id(session_id)

    async def touch(self, session_id: str, *, auto_title: str | None = None) -> None:
        """刷新会话的 updated_at；若传入 auto_title 则同时更新标题。"""
        update_fields: dict[str, Any] = {"updated_at": time.time()}
        if auto_title is not None:
            update_fields["title"] = auto_title
        await self._collection.update_one({"_id": session_id}, {"$set": update_fields})

    async def delete_with_checkpoints(self, session_id: str) -> tuple[bool, int]:
        """
        删除指定会话，并级联清理 LangGraph 的历史快照数据。

        返回：(是否命中并删除了会话, 清理掉的 checkpoint 文档总数)
        """
        delete_result = await self._collection.delete_one({"_id": session_id})
        if delete_result.deleted_count == 0:
            return False, 0

        # LangGraph MongoDBSaver 默认把快照写在同库的 checkpoints 和 checkpoint_writes 集合中，
        # 按 thread_id 精准清理，避免垃圾历史越积越多。
        db = self._db_manager.db
        cp_res = await db["checkpoints"].delete_many({"thread_id": session_id})
        cpw_res = await db["checkpoint_writes"].delete_many({"thread_id": session_id})
        cleaned = int(cp_res.deleted_count) + int(cpw_res.deleted_count)
        return True, cleaned

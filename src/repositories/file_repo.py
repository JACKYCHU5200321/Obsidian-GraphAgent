"""
文件注册表仓储（src.repositories.file_repo）。

职责：封装 MongoDB 的 file_registry 集合，集中管理笔记的同步状态查询、统计与更新。
"""
import re
from typing import Any

from src.core.database import DatabaseManager, db_manager


class FileRepository:
    """封装 file_registry 集合的数据访问。"""

    def __init__(self, manager: DatabaseManager = db_manager) -> None:
        self._db_manager = manager

    @property
    def _collection(self):
        return self._db_manager.file_registry

    async def get_by_path(self, rel_path: str) -> dict[str, Any] | None:
        """按相对路径查询单条文件同步记录。"""
        return await self._collection.find_one({"_id": rel_path})

    async def list_indexed_files(self, limit: int = 2000) -> list[dict[str, Any]]:
        """获取所有已同步（synced）或部分同步（partial）的文件记录，用于前端构建目录树。"""
        cursor = self._collection.find({"sync_status": {"$in": ["synced", "partial"]}})
        return await cursor.to_list(length=limit)

    async def list_all_paths(self) -> list[str]:
        """返回注册表中所有文件的相对路径（用于启动扫描检测离线删除）。"""
        paths: list[str] = []
        async for doc in self._collection.find({}, {"_id": 1}):
            paths.append(doc["_id"])
        return paths

    async def list_paths_under_folder(self, folder_rel_path: str) -> list[str]:
        """
        查询某个文件夹（含所有嵌套子文件夹）下已注册的全部文件相对路径。

        使用 re.escape 转义目录名中的特殊字符，并强制匹配末尾 '/'，
        确保查询 'AI' 时只命中 'AI/...'，绝不会误伤 'AIGC/...'。
        """
        prefix = folder_rel_path.strip().strip("/")
        if not prefix:
            return []
        escaped = re.escape(prefix)
        paths: list[str] = []
        async for doc in self._collection.find({"_id": {"$regex": f"^{escaped}/"}}, {"_id": 1}):
            paths.append(doc["_id"])
        return paths

    async def upsert_status(self, rel_path: str, fields: dict[str, Any]) -> None:
        """写入或更新某个文件的同步状态与元信息。"""
        await self._collection.update_one({"_id": rel_path}, {"$set": fields}, upsert=True)

    async def delete(self, rel_path: str) -> None:
        """从注册表注销指定文件。"""
        await self._collection.delete_one({"_id": rel_path})

    async def move_record(self, old_rel_path: str, new_rel_path: str, new_name: str, new_folder: str) -> bool:
        """
        安全迁移文件注册记录（先插新记录再删旧记录，避免中途中断导致记录丢失）。
        返回是否找到并迁移了旧记录。
        """
        old_doc = await self.get_by_path(old_rel_path)
        if not old_doc:
            return False

        new_doc = dict(old_doc)
        new_doc["_id"] = new_rel_path
        new_doc["file_name"] = new_name
        new_doc["folder_path"] = new_folder
        await self._collection.replace_one({"_id": new_rel_path}, new_doc, upsert=True)
        await self._collection.delete_one({"_id": old_rel_path})
        return True

    async def get_status_summary(self, problem_limit: int = 50) -> tuple[int, dict[str, int], list[dict[str, Any]]]:
        """
        汇总知识库同步健康状态。

        返回：(总文件数, {sync_status: 数量}, 异常/部分失败文件清单)
        """
        pipeline = [{"$group": {"_id": "$sync_status", "count": {"$sum": 1}}}]
        agg_docs = await self._collection.aggregate(pipeline).to_list(length=20)

        counts: dict[str, int] = {}
        total = 0
        for row in agg_docs:
            status_key = row.get("_id") or "unknown"
            count = int(row.get("count", 0))
            counts[status_key] = count
            total += count

        problem_cursor = (
            self._collection.find(
                {"sync_status": {"$in": ["error", "partial"]}},
                {"_id": 1, "sync_status": 1, "file_ext": 1},
            )
            .sort("_id", 1)
            .limit(problem_limit)
        )
        problem_files = await problem_cursor.to_list(length=problem_limit)
        return total, counts, problem_files

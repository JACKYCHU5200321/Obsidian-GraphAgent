"""
知识图谱边表仓储（src.repositories.graph_repo）。

职责：封装 MongoDB 的 knowledge_edges 集合，负责三元组的增删改查。
安全改进：按文件夹前缀匹配时使用 re.escape() 转义，避免文件夹名含 `+`、`(`、`.` 等字符时
引发正则报错或误匹配其它文件夹。
"""
import re
from typing import Any

from src.core.database import DatabaseManager, db_manager


class GraphRepository:
    """封装 knowledge_edges 集合的数据访问。"""

    def __init__(self, manager: DatabaseManager = db_manager) -> None:
        self._db_manager = manager

    @property
    def _collection(self):
        return self._db_manager.knowledge_edges

    async def replace_edges_for_file(self, rel_path: str, edges: list[dict[str, Any]]) -> None:
        """先清掉某文件的旧三元组，再写入新抽取的三元组。"""
        await self._collection.delete_many({"from_file": rel_path})
        if edges:
            await self._collection.insert_many(edges)

    async def delete_by_file(self, rel_path: str) -> None:
        """删除某文件关联的所有知识三元组。"""
        await self._collection.delete_many({"from_file": rel_path})

    async def update_file_path(self, old_rel_path: str, new_rel_path: str, new_folder: str) -> None:
        """文件移动/重命名时，同步更新三元组中的路径与目录字段。"""
        await self._collection.update_many(
            {"from_file": old_rel_path},
            {"$set": {"from_file": new_rel_path, "folder": new_folder}},
        )

    async def find_edges(
        self,
        *,
        folder: str | None = None,
        selected_files: list[str] | None = None,
        limit: int = 2000,
    ) -> list[dict[str, Any]]:
        """按选定文件或文件夹（支持子文件夹）查询知识三元组。"""
        query: dict[str, Any] = {}
        if selected_files:
            query["from_file"] = {"$in": selected_files}
        elif folder and folder.strip():
            # 精准匹配该文件夹本身或其子目录（例如 "AI" 匹配 "AI" 和 "AI/RAG"，不会误匹配 "AIGC"）
            escaped = re.escape(folder.strip().rstrip("/"))
            query["folder"] = {"$regex": f"^{escaped}(/|$)"}

        cursor = self._collection.find(query)
        return await cursor.to_list(length=limit)

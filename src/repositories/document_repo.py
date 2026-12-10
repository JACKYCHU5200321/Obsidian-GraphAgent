"""
文档父子切片与向量仓储（src.repositories.document_repo）。

职责：
1. 统一管理 MongoDB 的 document_parents（父块原文）和 Qdrant 的 obsidian_chunks（子块向量）；
2. 提供按单文件（selected_files）和按文件夹（target_folder）过滤的向量检索能力；
3. 提供单文件级联删除与零 Token 移动时的指针更新。
"""
from typing import Any

from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue, PointStruct

from src.core.database import DatabaseManager, db_manager


class DocumentRepository:
    """封装父块原文（MongoDB）与子块向量（Qdrant）的数据访问。"""

    def __init__(self, manager: DatabaseManager = db_manager) -> None:
        self._db_manager = manager

    @property
    def _parents(self):
        return self._db_manager.document_parents

    @property
    def _qdrant(self):
        return self._db_manager.qdrant_client

    @property
    def _collection_name(self) -> str:
        return self._db_manager.collection_name

    async def purge_by_file(self, rel_path: str) -> None:
        """清除某文件在 MongoDB 父块表和 Qdrant 向量库中的全部数据。"""
        await self._parents.delete_many({"source_file": rel_path})
        await self._qdrant.delete(
            collection_name=self._collection_name,
            points_selector=Filter(
                must=[FieldCondition(key="source_file", match=MatchValue(value=rel_path))]
            ),
        )

    async def replace_file_chunks(
        self,
        rel_path: str,
        parents: list[dict[str, Any]],
        points: list[PointStruct],
    ) -> None:
        """
        用新切好的父块与向量替换旧数据。

        【为什么要求调用方先把 Embedding 算完再调此方法？】
        这样即使外部 Embedding API 失败，也不会走到这里，旧索引完好无损，笔记不会「暂时消失」。
        """
        await self.purge_by_file(rel_path)
        if parents:
            await self._parents.insert_many(parents)
        if points:
            await self._qdrant.upsert(collection_name=self._collection_name, points=points)

    async def update_file_path(self, old_rel_path: str, new_rel_path: str, new_folder: str) -> None:
        """文件移动/重命名时，仅更新数据库里的路径指针（零 Token 消耗）。"""
        await self._parents.update_many(
            {"source_file": old_rel_path},
            {"$set": {"source_file": new_rel_path}},
        )
        await self._qdrant.set_payload(
            collection_name=self._collection_name,
            payload={"source_file": new_rel_path, "folder_path": new_folder},
            points=Filter(
                must=[FieldCondition(key="source_file", match=MatchValue(value=old_rel_path))]
            ),
        )

    async def search_children(
        self,
        query_vector: list[float],
        *,
        selected_files: list[str] | None = None,
        target_folder: str | None = None,
        folder_files: list[str] | None = None,
        limit: int = 5,
    ):
        """
        在 Qdrant 中按向量相似度检索最相关的子块。

        过滤优先级：
        1. selected_files（显式选了具体文件）→ 按 source_file 过滤；
        2. folder_files（由上层根据 target_folder 前缀匹配出的文件列表，兼容子文件夹）→ 按 source_file 过滤；
        3. target_folder（未传 folder_files 时兜底）→ 按 folder_path 精确过滤。
        """
        conditions: list[FieldCondition] = []

        target_files = selected_files or folder_files
        if target_files:
            if len(target_files) == 1:
                conditions.append(FieldCondition(key="source_file", match=MatchValue(value=target_files[0])))
            else:
                conditions.append(FieldCondition(key="source_file", match=MatchAny(any=target_files)))
        elif target_folder and target_folder.strip():
            conditions.append(
                FieldCondition(key="folder_path", match=MatchValue(value=target_folder.strip()))
            )

        qdrant_filter = Filter(must=conditions) if conditions else None
        response = await self._qdrant.query_points(
            collection_name=self._collection_name,
            query=query_vector,
            query_filter=qdrant_filter,
            limit=limit,
        )
        return response.points

    async def get_parents_by_ids(self, parent_ids: list[str]) -> dict[str, dict[str, Any]]:
        """批量回捞父块原文，返回 {parent_id: doc} 字典。"""
        if not parent_ids:
            return {}
        cursor = self._parents.find({"parent_id": {"$in": parent_ids}})
        docs = await cursor.to_list(length=len(parent_ids))
        return {doc["parent_id"]: doc for doc in docs}

    async def list_parents_in_scope(
        self,
        *,
        selected_files: list[str] | None = None,
        folder_files: list[str] | None = None,
        limit: int = 3000,
    ) -> list[dict[str, Any]]:
        """按检索范围拉取候选父块列表（供本地内存 BM25 关键词检索路使用）。"""
        query: dict[str, Any] = {}
        target_files = selected_files or folder_files
        if target_files:
            query["source_file"] = {"$in": target_files}

        cursor = self._parents.find(
            query,
            {"_id": 0, "parent_id": 1, "source_file": 1, "full_context": 1},
        )
        return await cursor.to_list(length=limit)

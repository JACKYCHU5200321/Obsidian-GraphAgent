"""
知识库查询业务服务（src.services.vault_service）。

职责：
1. 生成前端检索范围下拉框所需的目录树（folders + files）；
2. 汇总知识库文件同步健康状态（synced / partial / error 统计与异常文件列表）。
"""
from src.repositories.file_repo import FileRepository
from src.schemas.vault import ProblemFileItem, VaultStatusResponse, VaultTreeResponse


class VaultService:
    """封装知识库目录树与索引状态查询。"""

    def __init__(self, file_repo: FileRepository) -> None:
        self._file_repo = file_repo

    async def get_vault_tree(self) -> VaultTreeResponse:
        """返回已同步（synced）和部分同步（partial）的文件与文件夹列表。"""
        docs = await self._file_repo.list_indexed_files(limit=2000)
        folders: set[str] = set()
        files: list[str] = []

        for doc in docs:
            files.append(doc["_id"])
            folder = (doc.get("folder_path") or "").strip()
            if folder and folder != ".":
                folders.add(folder)

        return VaultTreeResponse(
            folders=sorted(folders),
            files=sorted(files),
        )

    async def get_vault_status(self) -> VaultStatusResponse:
        """汇总知识库索引同步健康度，方便快速发现解析失败的笔记或 PDF。"""
        total, counts, problem_docs = await self._file_repo.get_status_summary(problem_limit=50)
        problem_items = [
            ProblemFileItem(
                path=doc["_id"],
                sync_status=doc.get("sync_status", "unknown"),
                file_ext=doc.get("file_ext", ""),
            )
            for doc in problem_docs
        ]
        return VaultStatusResponse(
            total=total,
            counts_by_status=counts,
            problem_files=problem_items,
        )

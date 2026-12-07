"""
知识库目录与同步状态的数据契约（src.schemas.vault）。
"""
from pydantic import BaseModel, Field


class VaultTreeResponse(BaseModel):
    """GET /api/vault-tree 返回结构：供前端下拉框选择检索范围。"""

    folders: list[str] = Field(default_factory=list, description="已索引笔记所在的文件夹列表（已排序）")
    files: list[str] = Field(default_factory=list, description="已索引笔记的相对路径列表（已排序）")


class ProblemFileItem(BaseModel):
    """同步异常或部分失败的文件摘要，方便用户排查哪些笔记没入库成功。"""

    path: str = Field(..., description="文件相对路径")
    sync_status: str = Field(..., description="当前同步状态：error 或 partial")
    file_ext: str = Field(default="", description="文件后缀（如 .md / .pdf）")


class VaultStatusResponse(BaseModel):
    """GET /api/vault/status 返回结构：知识库入库健康度总览。"""

    total: int = Field(..., description="注册表记录的总文件数")
    counts_by_status: dict[str, int] = Field(
        default_factory=dict,
        description="按 sync_status 分组的文件数量（synced/partial/error/ignored/processing/pending）",
    )
    problem_files: list[ProblemFileItem] = Field(
        default_factory=list,
        description="状态为 error 或 partial 的文件清单（最多展示前 50 条）",
    )

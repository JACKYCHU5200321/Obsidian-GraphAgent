"""
集中式环境配置模块（src.core.config）。

【为什么要集中管理配置？】
1. 避免在代码各处写死路径、端口、API Key 或模型名称；
2. 启动时自动做类型校验（Pydantic Settings），缺少必填项立刻报错，不会跑到一半才崩；
3. 统一把运行期缓存（如 tiktoken 词表、临时文件）重定向到 E 盘项目目录，确保不占用 C 盘空间。
"""
import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录：当前文件位于 src/core/config.py，往上 3 层即仓库根目录（E:\workspace\ObsidianAgent）
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """全局强类型配置对象，所有字段优先从环境变量或根目录 .env 文件读取。"""

    # ---- [1] 物理路径与本地存储（默认落在 E 盘项目目录内，不占 C 盘） ----
    OBSIDIAN_VAULT_PATH: str = Field(..., description="Obsidian 仓库的绝对物理路径（必填）")
    VHDX_MOUNT_LETTER: str = Field(default="V", description="NTFS 虚拟磁盘盘符")
    CACHE_DIR: str = Field(default=".cache", description="运行期缓存根目录（相对路径则基于项目根目录）")
    LOG_DIR: str = Field(default="logs", description="滚动日志文件存放目录")

    # ---- [2] 数据库连接配置 ----
    MONGODB_URI: str = Field(default="mongodb://localhost:27017/", description="MongoDB 连接串")
    MONGODB_DB_NAME: str = Field(default="obsidian_agent", description="MongoDB 业务数据库名")
    MONGODB_MAX_POOL_SIZE: int = Field(default=20, ge=1, le=100, description="MongoDB 连接池上限（控内存）")
    QDRANT_URL: str = Field(default="http://localhost:6333", description="Qdrant 服务地址")
    QDRANT_COLLECTION_NAME: str = Field(default="obsidian_chunks", description="Qdrant 向量集合名")
    EMBEDDING_DIMENSION: int = Field(default=1024, description="向量维度（需与 EMBEDDING_MODEL 匹配）")

    # ---- [3] 阿里云 DashScope / Qwen 平台 ----
    DASHSCOPE_API_KEY: str = Field(..., description="阿里云 DashScope API Key（必填）")
    DASHSCOPE_BASE_HTTP_API_URL: str = Field(
        default="https://dashscope-intl.aliyuncs.com/api/v1",
        description="DashScope 原生 HTTP 接口基地址（用于向量化与多模态视觉）",
    )
    QWEN_BASE_URL: str = Field(
        default="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        description="Qwen OpenAI 兼容接口基地址（用于学习答疑与三元组抽取）",
    )
    EMBEDDING_MODEL: str = Field(default="text-embedding-v3", description="文本向量化模型")
    EMBEDDING_BASE_URL: str = Field(
        default="",
        description="独立 OpenAI 兼容 Embedding 接口地址（如硅基流动 https://api.siliconflow.cn/v1）；留空则走 DashScope 原生接口",
    )
    EMBEDDING_API_KEY: str = Field(
        default="",
        description="独立 Embedding API Key；留空则自动复用 DASHSCOPE_API_KEY",
    )
    VISION_MODEL: str = Field(default="qwen-vl-max", description="图片多模态理解模型")
    LEARNING_MODEL: str = Field(default="qwen4-max", description="学习模式主推理模型")
    EXTRACTION_MODEL: str = Field(default="deepseek-flash", description="知识三元组抽取轻量模型")
    EXTRACTION_BASE_URL: str = Field(
        default="",
        description="独立三元组抽取接口地址（留空则复用 QWEN_BASE_URL）",
    )
    EXTRACTION_API_KEY: str = Field(
        default="",
        description="独立三元组抽取 API Key（留空则复用 DASHSCOPE_API_KEY）",
    )

    # ---- [4] DeepSeek 平台 ----
    DEEPSEEK_API_KEY: str = Field(..., description="DeepSeek API Key（必填）")
    DEEPSEEK_BASE_URL: str = Field(default="https://api.deepseek.com", description="DeepSeek 接口地址")
    DEEPSEEK_MODEL: str = Field(default="deepseek-v4-pro", description="整理模式深度推理模型")
    ROUTER_MODEL: str = Field(default="deepseek-flash", description="意图路由极速分类模型")

    # ---- [5] Hybrid 混合检索（BM25 + 向量 RRF）与 Rerank 重排序 ----
    BM25_ENABLED: bool = Field(default=True, description="是否开启本地内存 BM25 关键词双路混合召回")
    BM25_TOP_K: int = Field(default=15, ge=1, le=50, description="BM25 关键词路召回的候选父块数量")
    HYBRID_RRF_TOP_K: int = Field(
        default=16,
        ge=2,
        le=40,
        description="向量路与 BM25 路经 RRF 融合后送入 Reranker 的最大候选父块数量",
    )
    RERANK_ENABLED: bool = Field(default=True, description="是否开启检索后 Rerank 重排序")
    RERANK_MODEL: str = Field(default="Qwen/Qwen3-Reranker-8B", description="重排序模型名称")
    RERANK_BASE_URL: str = Field(
        default="https://api.siliconflow.cn/v1/rerank",
        description="Rerank 接口完整地址（兼容硅基流动 / Jina / Cohere /v1/rerank 协议）",
    )
    RERANK_API_KEY: str = Field(
        default="",
        description="独立 Rerank API Key；留空则自动复用 EMBEDDING_API_KEY 或 DASHSCOPE_API_KEY",
    )
    RETRIEVE_CANDIDATE_CHILDREN: int = Field(
        default=20,
        ge=3,
        le=50,
        description="第一阶段 Qdrant 向量粗召回的子块数量",
    )
    RERANK_TOP_N: int = Field(
        default=5,
        ge=1,
        le=20,
        description="第二阶段 Rerank 精排后最终保留的父块数量",
    )
    RERANK_MIN_SCORE: float = Field(
        default=0.10,
        ge=0.0,
        le=1.0,
        description="Rerank 相关性最低分数门槛（过滤凑数的无关噪音片段）",
    )

    # ---- [6] Tavily 联网搜索（可选） ----
    TAVILY_API_KEY: str = Field(default="", description="Tavily 搜索 API Key（留空不影响启动）")

    # ---- [6] Web 服务与并发/内存保护参数 ----
    CORS_ORIGINS: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        description="允许跨域访问的前端地址，多个用英文逗号分隔",
    )
    INGEST_MAX_CONCURRENCY: int = Field(default=10, ge=1, le=50, description="同时入库的最大文件数")
    EXTRACTION_MAX_CONCURRENCY: int = Field(default=5, ge=1, le=30, description="同时抽取三元组的最大并发数")
    WATCHER_QUEUE_MAXSIZE: int = Field(default=200, ge=10, le=5000, description="文件监听队列上限（防内存堆积）")
    LOG_LEVEL: str = Field(default="INFO", description="日志级别：DEBUG / INFO / WARNING / ERROR")

    # Pydantic v2 标准配置写法（替代旧版 class Config，消除弃用警告）
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",  # .env 中若有多余的辅助变量，忽略而不报错
    )

    @property
    def cache_path(self) -> Path:
        """返回解析后的绝对缓存目录路径（相对路径默认落到项目根目录，即 E 盘）。"""
        p = Path(self.CACHE_DIR)
        return p if p.is_absolute() else (PROJECT_ROOT / p)

    @property
    def log_path(self) -> Path:
        """返回解析后的绝对日志目录路径。"""
        p = Path(self.LOG_DIR)
        return p if p.is_absolute() else (PROJECT_ROOT / p)

    @property
    def cors_origin_list(self) -> list[str]:
        """将逗号分隔的 CORS_ORIGINS 字符串解析为干净的列表。"""
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    def ensure_local_dirs_and_env(self) -> None:
        """
        确保本地缓存与日志目录存在，并将第三方库缓存环境变量重定向到 E 盘。

        说明：
        - tiktoken 默认会把编码词表下载到系统的 TEMP 目录（Windows 下通常是 C 盘）；
        - 在程序启动早期设置 TIKTOKEN_CACHE_DIR，可把词表稳稳放在本项目 .cache/tiktoken 下。
        """
        tiktoken_dir = self.cache_path / "tiktoken"
        tmp_dir = self.cache_path / "tmp"
        tiktoken_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        self.log_path.mkdir(parents=True, exist_ok=True)

        # 使用 setdefault：如果外部已经显式指定了环境变量则尊重外部，否则定向到本项目 E 盘缓存
        os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(tiktoken_dir))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    获取全局唯一配置实例（带缓存）。

    为什么用函数 + lru_cache 而不是只暴露一个裸全局变量？
    方便在单元测试中通过 get_settings.cache_clear() 或 FastAPI Depends 替换为测试配置！
    """
    cfg = Settings()
    cfg.ensure_local_dirs_and_env()
    return cfg

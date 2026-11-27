"""
集中式环境配置：用 Pydantic Settings 从 .env 读取所有配置项。

好处：配置和代码分离，换环境（换密钥、换路径）只改 .env，不动代码。
带默认值的字段即使 .env 没写也能用；无默认值的（如各类 API Key）缺失会在启动时报错。
"""
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    # 物理路径
    OBSIDIAN_VAULT_PATH: str                          # Obsidian 仓库绝对路径（必填）
    VHDX_MOUNT_LETTER: str = "V"                      # exFAT 方案挂载的 NTFS 虚拟盘盘符

    # 数据库连接
    MONGODB_URI: str = "mongodb://localhost:27017/"
    QDRANT_URL: str = "http://localhost:6333"

    # 阿里云 DashScope（向量化 / 图片解析 / 学习模式 Qwen）
    DASHSCOPE_API_KEY: str                            # 必填
    DASHSCOPE_BASE_HTTP_API_URL: str = "https://dashscope-intl.aliyuncs.com/api/v1"
    EMBEDDING_MODEL: str = "text-embedding-v3"
    VISION_MODEL: str = "qwen-vl-max"
    LOG_LEVEL: str = "INFO"

    # DeepSeek（整理模式推理）
    DEEPSEEK_API_KEY: str                             # 必填
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-chat"

    # Qwen（学习模式推理 + 三元组抽取，走 DashScope 的 OpenAI 兼容端点）
    LEARNING_MODEL: str = "qwen4-max"        # 学习模式主模型
    EXTRACTION_MODEL: str = "qwen3.7-plus"  # 三元组抽取模型（调用频繁，用轻量省钱的）
    QWEN_BASE_URL: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"

    # Tavily（联网搜索）
    TAVILY_API_KEY: str = ""   # 默认空：没配 key 也不会让 app 启动崩溃，只是搜索会返回错误提示

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()

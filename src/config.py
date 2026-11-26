from pydantic_settings import BaseSettings
from pathlib import Path

class Settings(BaseSettings):
    OBSIDIAN_VAULT_PATH: str
    VHDX_MOUNT_LETTER: str = "V"
    MONGODB_URI: str = "mongodb://localhost:27017/"
    QDRANT_URL: str = "http://localhost:6333"
    DASHSCOPE_API_KEY: str
    DASHSCOPE_BASE_HTTP_API_URL: str = "https://dashscope-intl.aliyuncs.com/api/v1"
    EMBEDDING_MODEL: str = "text-embedding-v3"
    VISION_MODEL: str = "qwen-vl-max"
    LOG_LEVEL: str = "INFO"

    DEEPSEEK_API_KEY: str
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-chat"
  
    QWEN38MAX_MODEL: str = "qwen3.8-max"
    QWEN_BASE_URL: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"

    TAVILY_API_KEY: str = ""   # Tavily 联网搜索 API Key

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()
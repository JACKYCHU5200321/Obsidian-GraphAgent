"""
Pytest 全局测试夹具（tests/conftest.py）。

【为什么要写 conftest.py？】
企业级测试必须做到「离线可跑、零外部费用、互不污染」：
这里提供 mock 用的测试配置，所有缓存/日志都落在 pytest 临时目录里，
不读取你的真实 API Key，也不碰你的真实数据库。
"""
from pathlib import Path

import pytest

from src.core.config import Settings


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """构造一份完全隔离的测试配置对象（使用 pytest 提供的临时目录）。"""
    return Settings(
        _env_file=None,  # 显式跳过根目录 .env，保证测试在任何机器上结果一致
        OBSIDIAN_VAULT_PATH=str(tmp_path / "vault"),
        CACHE_DIR=str(tmp_path / ".cache"),
        LOG_DIR=str(tmp_path / "logs"),
        DASHSCOPE_API_KEY="test-dashscope-key",
        DEEPSEEK_API_KEY="test-deepseek-key",
        CORS_ORIGINS="http://localhost:5173, http://127.0.0.1:5173 ",
    )

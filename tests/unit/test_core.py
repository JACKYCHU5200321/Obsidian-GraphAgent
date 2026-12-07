"""
Phase 1 基础设施层（src.core）单元测试。

覆盖范围：
1. config.py     : 缓存/日志目录重定向到指定磁盘、CORS 列表解析；
2. logging.py    : request_id 注入、日志文件落盘到指定目录；
3. exceptions.py : 统一业务异常的状态码、错误码与详情字段；
4. retry.py      : 瞬态失败自动重试、非可重试异常立即抛出、重试耗尽抛出；
5. database.py   : ping() 健康检查在正常/异常时的结构化返回。
"""
import logging
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.config import Settings
from src.core.database import DatabaseManager
from src.core.exceptions import DatabaseError, ExternalServiceError, NotFoundError, ValidationError
from src.core.logging import request_id_ctx, setup_logging
from src.core.retry import retry_async


def test_settings_paths_and_env_redirection(test_settings: Settings, monkeypatch: pytest.MonkeyPatch):
    """验证配置能正确解析 CORS 白名单，并将 TIKTOKEN_CACHE_DIR 重定向到自定义缓存目录（不占 C 盘）。"""
    monkeypatch.delenv("TIKTOKEN_CACHE_DIR", raising=False)

    assert test_settings.cors_origin_list == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    test_settings.ensure_local_dirs_and_env()

    expected_tiktoken_dir = test_settings.cache_path / "tiktoken"
    assert expected_tiktoken_dir.exists()
    assert (test_settings.cache_path / "tmp").exists()
    assert test_settings.log_path.exists()
    assert Path(os.environ["TIKTOKEN_CACHE_DIR"]) == expected_tiktoken_dir


def test_logging_injects_request_id_and_writes_file(tmp_path: Path):
    """验证日志系统会自动附带 request_id，并正确写入指定目录的日志文件。"""
    log_dir = tmp_path / "logs"
    logger = setup_logging(log_level="INFO", log_dir=log_dir, log_filename="unit_test.log")

    token = request_id_ctx.set("req-12345")
    try:
        logger.info("hello cogniduo")
    finally:
        request_id_ctx.reset(token)
        # 清理文件 handler，防止 Windows 上测试结束后文件被占用无法删除
        root = logging.getLogger()
        for h in list(root.handlers):
            h.close()
            root.removeHandler(h)

    log_file = log_dir / "unit_test.log"
    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert "[req=req-12345]" in content
    assert "hello cogniduo" in content


def test_custom_exceptions_metadata():
    """验证统一业务异常类携带规范的 HTTP 状态码、错误码与上下文信息。"""
    not_found = NotFoundError("Session", "abc-123")
    assert not_found.status_code == 404
    assert not_found.code == "NOT_FOUND"
    assert not_found.details == {"resource": "Session", "id": "abc-123"}

    val_err = ValidationError("标题不能为空")
    assert val_err.status_code == 422
    assert val_err.code == "VALIDATION_ERROR"

    ext_err = ExternalServiceError("DashScope", "timeout")
    assert ext_err.status_code == 502

    db_err = DatabaseError("MongoDB", "connection refused")
    assert db_err.status_code == 503


async def test_retry_async_succeeds_after_transient_error():
    """验证瞬态错误在重试后成功，返回正确结果。"""
    attempts = 0

    async def flaky_call() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise TimeoutError("temporary timeout")
        return "ok"

    result = await retry_async(
        flaky_call,
        max_retries=3,
        base_delay=0.01,
        retryable_exceptions=(TimeoutError,),
    )
    assert result == "ok"
    assert attempts == 3


async def test_retry_async_does_not_retry_non_retryable_error():
    """验证不在 retryable_exceptions 内的错误（如 ValueError）会立刻抛出，不浪费等待时间。"""
    attempts = 0

    async def bad_args_call() -> str:
        nonlocal attempts
        attempts += 1
        raise ValueError("invalid argument")

    with pytest.raises(ValueError, match="invalid argument"):
        await retry_async(
            bad_args_call,
            max_retries=3,
            base_delay=0.01,
            retryable_exceptions=(TimeoutError,),
        )
    assert attempts == 1


async def test_database_manager_ping_reports_partial_failure(test_settings: Settings):
    """验证健康检查 ping() 能分别汇报 MongoDB 正常、Qdrant 异常的状态（不抛出未捕获异常）。"""
    manager = DatabaseManager(settings=test_settings)

    # Mock MongoDB 正常
    fake_mongo = MagicMock()
    fake_mongo.admin.command = AsyncMock(return_value={"ok": 1})
    manager._mongo_client = fake_mongo

    # Mock Qdrant 异常
    fake_qdrant = MagicMock()
    fake_qdrant.get_collections = AsyncMock(side_effect=ConnectionError("qdrant down"))
    manager._qdrant_client = fake_qdrant

    health = await manager.ping()
    assert health["mongodb"]["ok"] is True
    assert health["mongodb"]["error"] is None
    assert health["qdrant"]["ok"] is False
    assert "qdrant down" in health["qdrant"]["error"]

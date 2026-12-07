"""
Phase 2 API 接口集成测试（tests/integration/test_api.py）。

【为什么要写接口集成测试？】
通过 httpx 的 ASGITransport 直接在内存中请求 FastAPI 应用，并用 dependency_overrides
注入内存版假仓储（FakeRepo），做到：
- 不连真实 MongoDB / Qdrant，不花一分钱大模型 API；
- 端到端验证路由、Pydantic 参数校验、Service 业务编排、全局异常 404/422 转换、X-Request-ID 响应头。
"""
import time
import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.api.app import create_app
from src.api.deps import (
    get_chat_service,
    get_db_manager,
    get_session_service,
    get_vault_service,
)
from src.core.config import Settings
from src.services.chat_service import ChatService
from src.services.session_service import SessionService
from src.services.vault_service import VaultService


class FakeSessionRepo:
    """纯内存版会话仓储，模拟 MongoDB chat_sessions + checkpoints 级联清理行为。"""

    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.checkpoints: dict[str, int] = {}

    async def create(self, title: str) -> dict[str, Any]:
        sid = str(uuid.uuid4())
        now = time.time()
        doc = {"_id": sid, "title": title, "created_at": now, "updated_at": now}
        self.sessions[sid] = doc
        self.checkpoints[sid] = 3  # 假装该会话在 LangGraph 中有 3 条快照
        return doc

    async def get_by_id(self, session_id: str) -> dict[str, Any] | None:
        return self.sessions.get(session_id)

    async def list_sessions(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        ordered = sorted(self.sessions.values(), key=lambda d: d["updated_at"], reverse=True)
        return ordered[offset : offset + limit]

    async def update_title(self, session_id: str, title: str) -> dict[str, Any] | None:
        if session_id not in self.sessions:
            return None
        self.sessions[session_id]["title"] = title
        self.sessions[session_id]["updated_at"] = time.time()
        return self.sessions[session_id]

    async def touch(self, session_id: str, *, auto_title: str | None = None) -> None:
        if session_id in self.sessions:
            self.sessions[session_id]["updated_at"] = time.time()
            if auto_title is not None:
                self.sessions[session_id]["title"] = auto_title

    async def delete_with_checkpoints(self, session_id: str) -> tuple[bool, int]:
        if session_id not in self.sessions:
            return False, 0
        del self.sessions[session_id]
        cleaned = self.checkpoints.pop(session_id, 0)
        return True, cleaned


class FakeFileRepo:
    """纯内存版文件仓储，模拟 file_registry 目录树与同步状态统计。"""

    async def list_indexed_files(self, limit: int = 2000) -> list[dict[str, Any]]:
        return [
            {"_id": "AI/RAG.md", "folder_path": "AI", "sync_status": "synced"},
            {"_id": "AI/Agent/LangGraph.md", "folder_path": "AI/Agent", "sync_status": "partial"},
            {"_id": "README.md", "folder_path": ".", "sync_status": "synced"},
        ][:limit]

    async def get_status_summary(self, problem_limit: int = 50):
        return (
            4,
            {"synced": 2, "partial": 1, "error": 1},
            [
                {"_id": "AI/Agent/LangGraph.md", "sync_status": "partial", "file_ext": ".md"},
                {"_id": "Papers/scan.pdf", "sync_status": "error", "file_ext": ".pdf"},
            ][:problem_limit],
        )


class FakeAgent:
    """模拟 LangGraph 编译后的应用，仅用于验证历史消息过滤逻辑。"""

    async def aget_state(self, _config: dict[str, Any]):
        return SimpleNamespace(
            values={
                "messages": [
                    HumanMessage(content="什么是 RAG？"),
                    AIMessage(content="", tool_calls=[{"name": "web_search", "args": {"query": "RAG"}, "id": "1"}]),
                    ToolMessage(content="搜索结果...", tool_call_id="1"),
                    AIMessage(content="RAG 是检索增强生成。"),
                ]
            }
        )


class FakeDbManager:
    """模拟 DatabaseManager.ping()，支持测试正常(200)和降级(503)两种场景。"""

    def __init__(self, *, mongo_ok: bool = True, qdrant_ok: bool = True) -> None:
        self.mongo_ok = mongo_ok
        self.qdrant_ok = qdrant_ok

    async def ping(self) -> dict[str, Any]:
        return {
            "mongodb": {"ok": self.mongo_ok, "error": None if self.mongo_ok else "timeout"},
            "qdrant": {"ok": self.qdrant_ok, "error": None if self.qdrant_ok else "unreachable"},
        }


@pytest.fixture
def test_app(test_settings: Settings):
    """构建挂载了 Fake 依赖的 FastAPI 测试应用。"""
    app = create_app(settings=test_settings, enable_lifespan=False)
    fake_session_repo = FakeSessionRepo()
    fake_file_repo = FakeFileRepo()
    fake_agent = FakeAgent()
    fake_db = FakeDbManager()

    app.dependency_overrides[get_db_manager] = lambda: fake_db
    app.dependency_overrides[get_session_service] = lambda: SessionService(
        repo=fake_session_repo,
        agent_runner=fake_agent,
    )
    app.dependency_overrides[get_vault_service] = lambda: VaultService(file_repo=fake_file_repo)
    app.dependency_overrides[get_chat_service] = lambda: ChatService(
        session_repo=fake_session_repo,
        agent_runner=fake_agent,
    )
    return app, fake_db


async def test_health_endpoint_ok_and_degraded(test_app):
    """验证 /api/health 在依赖全正常时返回 200，任一依赖异常时返回 503。"""
    app, fake_db = test_app
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res_ok = await client.get("/api/health")
        assert res_ok.status_code == 200
        assert res_ok.json()["status"] == "ok"
        assert "X-Request-ID" in res_ok.headers

        fake_db.qdrant_ok = False
        res_bad = await client.get("/api/health")
        assert res_bad.status_code == 503
        assert res_bad.json()["status"] == "degraded"
        assert res_bad.json()["dependencies"]["qdrant"]["ok"] is False


async def test_session_full_crud_and_cascade_delete(test_app):
    """验证会话新建(201) -> 列表 -> 重命名(PATCH) -> 拉取历史 -> 删除(级联清 checkpoint) -> 404。"""
    app, _ = test_app
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. 新建会话
        create_res = await client.post("/api/sessions", json={"title": "RAG 学习笔记"})
        assert create_res.status_code == 201
        created = create_res.json()
        sid = created["_id"]
        assert created["title"] == "RAG 学习笔记"

        # 2. 列出会话（分页参数生效）
        list_res = await client.get("/api/sessions?limit=10&offset=0")
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

        # 3. 重命名会话
        patch_res = await client.patch(f"/api/sessions/{sid}", json={"title": "GraphRAG 精读"})
        assert patch_res.status_code == 200
        assert patch_res.json()["title"] == "GraphRAG 精读"

        # 4. 拉取历史：验证工具消息与 tool_calls 中间产物已被过滤
        hist_res = await client.get(f"/api/sessions/{sid}/history")
        assert hist_res.status_code == 200
        assert hist_res.json() == [
            {"role": "user", "content": "什么是 RAG？"},
            {"role": "assistant", "content": "RAG 是检索增强生成。"},
        ]

        # 5. 删除会话：确认级联清理了 3 条 checkpoint
        del_res = await client.delete(f"/api/sessions/{sid}")
        assert del_res.status_code == 200
        assert del_res.json()["cleaned_checkpoints"] == 3

        # 6. 再次删除同一会话应返回标准 404 ErrorResponse
        del_again = await client.delete(f"/api/sessions/{sid}")
        assert del_again.status_code == 404
        err = del_again.json()["error"]
        assert err["code"] == "NOT_FOUND"
        assert err["request_id"] != "-"


async def test_chat_and_session_validation_errors(test_app):
    """验证不存在的 session_id 发起对话返回 404，非法参数返回 422。"""
    app, _ = test_app
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 不存在的 session_id -> 404
        chat_res = await client.post(
            "/api/chat",
            json={"session_id": "non-existent-id", "query": "你好"},
        )
        assert chat_res.status_code == 404
        assert chat_res.json()["error"]["code"] == "NOT_FOUND"

        # 非法 force_intent -> 422
        bad_intent = await client.post(
            "/api/chat",
            json={"session_id": "abc", "query": "你好", "force_intent": "invalid_mode"},
        )
        assert bad_intent.status_code == 422

        # 空白标题 -> 422
        bad_title = await client.post("/api/sessions", json={"title": "   "})
        assert bad_title.status_code == 422


async def test_vault_tree_and_status_endpoints(test_app):
    """验证 /api/vault-tree 和 /api/vault/status 返回结构与统计逻辑。"""
    app, _ = test_app
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        tree_res = await client.get("/api/vault-tree")
        assert tree_res.status_code == 200
        tree = tree_res.json()
        assert tree["folders"] == ["AI", "AI/Agent"]
        assert tree["files"] == ["AI/Agent/LangGraph.md", "AI/RAG.md", "README.md"]

        status_res = await client.get("/api/vault/status")
        assert status_res.status_code == 200
        st = status_res.json()
        assert st["total"] == 4
        assert st["counts_by_status"]["error"] == 1
        assert len(st["problem_files"]) == 2

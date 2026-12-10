"""
Phase 3 写侧数据摄入（src.ingestion）单元测试。

覆盖范围：
1. privacy.py : 双层隐私拦截（.ragignore 路径匹配 + YAML Frontmatter）；
2. chunker.py : 父子两级切块与 uuid5 确定性 ID（幂等保障）；
3. loaders/   : MarkdownLoader / 后缀注册表；
4. watcher.py : 真正的尾沿防抖（连续多次保存合并为最后一次、删除事件取消 pending 定时器）。
"""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.ingestion import pipeline
from src.ingestion.chunker import split_markdown_parent_child
from src.ingestion.loaders import get_loader, is_supported_file
from src.ingestion.privacy import PrivacyFilter
from src.ingestion.watcher import DebouncedAsyncHandler


def test_privacy_filter_path_and_frontmatter(tmp_path: Path):
    """验证路径黑名单和 YAML Frontmatter 隐私标签均能准确拦截。"""
    ignore_file = tmp_path / ".ragignore"
    ignore_file.write_text("Private/\n*secret*.md\n", encoding="utf-8")

    pf = PrivacyFilter(ignore_file_path=ignore_file)
    assert pf.is_path_ignored(".obsidian/workspace.json") is True
    assert pf.is_path_ignored("Private/diary.md") is True
    assert pf.is_path_ignored("AI/my_secret_note.md") is True
    assert pf.is_path_ignored("AI/RAG.md") is False

    # Frontmatter 拦截规则
    assert pf.is_frontmatter_ignored("---\nprivate: true\n---\n正文") is True
    assert pf.is_frontmatter_ignored("---\nrag: ignore\n---\n正文") is True
    assert pf.is_frontmatter_ignored("---\ntags: [ai, no-rag]\n---\n正文") is True
    assert pf.is_frontmatter_ignored("---\ntags: [ai, rag]\n---\n正文") is False


def test_chunker_deterministic_ids_and_parent_child_relation():
    """验证同一篇笔记切块两次生成的 parent_id / child_id 完全一致（幂等）。"""
    md = (
        "# 第一章\n"
        + ("向量检索原理说明。" * 40)
        + "\n## 1.1 子节\n"
        + ("父子分块能够兼顾精准向量匹配与完整章节上下文还原。" * 3)
    )
    parents1, children1 = split_markdown_parent_child(md, "AI/RAG.md")
    parents2, children2 = split_markdown_parent_child(md, "AI/RAG.md")

    assert len(parents1) == 2
    assert len(children1) >= 2
    assert [p["parent_id"] for p in parents1] == [p["parent_id"] for p in parents2]
    assert [c["child_id"] for c in children1] == [c["child_id"] for c in children2]
    # 每个子块的 parent_id 都必须能对应回父块集合
    parent_ids = {p["parent_id"] for p in parents1}
    assert all(c["parent_id"] in parent_ids for c in children1)


def test_chunker_strips_yaml_and_merges_hollow_headers():
    """验证顶部 YAML 属性头会被干净剥离，且无正文的空洞一级大标题会自动合并到下一个子章节。"""
    md = (
        "---\n"
        "tags: [AI, RAG]\n"
        "license: MIT\n"
        "---\n"
        "# 第二章：Agent 框架对比\n\n"
        "## 2.1 LangGraph 状态机\n"
        "LangGraph 使用有向图与共享状态机来编排多步工具调用与记忆持久化，适合复杂生产级智能体。\n"
    )
    parents, children = split_markdown_parent_child(md, "AI/Frameworks.md")

    # YAML 头不应单独成块，空洞 H1 应与 2.1 合并为同一个完整父块
    assert len(parents) == 1
    ctx = parents[0]["full_context"]
    assert "license: MIT" not in ctx
    assert "# 第二章：Agent 框架对比" in ctx
    assert "## 2.1 LangGraph 状态机" in ctx
    assert len(children) >= 1


def test_chunker_splits_h3_and_caps_oversized_parents_with_breadcrumb():
    """验证三级标题 ### 会独立成块，且超过 1800 字的超长小节会自动拆分并附带章节面包屑。"""
    long_section = "# 顶层指南\n## 核心模块\n### 超长代码小节\n" + ("这是一段很长的技术实现细节说明。\n" * 160)
    parents, _ = split_markdown_parent_child(long_section, "AI/LongNote.md")

    assert len(parents) >= 2
    assert all(len(p["full_context"]) <= 1850 for p in parents)
    # 拆分出来的第 2 个父块顶部必须自动带有所属章节面包屑，不丢失上下文
    assert "[所属章节: 顶层指南 > 核心模块 > 超长代码小节]" in parents[1]["full_context"]


async def test_markdown_loader_and_registry(tmp_path: Path):
    """验证后缀注册表支持 .md/.pdf 并拒绝其它后缀，MarkdownLoader 能正常读出文本。"""
    md_file = tmp_path / "note.md"
    md_file.write_text("# Hello\nCogniDuo", encoding="utf-8")

    assert is_supported_file(md_file) is True
    assert is_supported_file(tmp_path / "paper.pdf") is True
    assert is_supported_file(tmp_path / "image.png") is False

    loader = get_loader(md_file)
    assert loader is not None
    loaded = await loader.load(md_file)
    assert "CogniDuo" in loaded.content


async def test_watcher_true_trailing_debounce_and_delete_cancels_pending(tmp_path: Path):
    """验证真尾沿防抖：短时间内连续触发 3 次 modified 只投递 1 次；触发 deleted 会取消排队中的 modified。"""
    queue: asyncio.Queue = asyncio.Queue(maxsize=20)
    loop = asyncio.get_running_loop()
    pf = PrivacyFilter(ignore_file_path=tmp_path / "nonexistent.ragignore")

    handler = DebouncedAsyncHandler(
        queue,
        loop,
        debounce_seconds=0.12,
        vault_path=tmp_path,
        privacy=pf,
    )
    try:
        note_a = tmp_path / "AI" / "note_a.md"
        evt_a = SimpleNamespace(is_directory=False, src_path=str(note_a))

        # 连续保存 3 次（每次间隔 30ms < 120ms），应当合并为 1 次
        handler.on_modified(evt_a)
        await asyncio.sleep(0.03)
        handler.on_modified(evt_a)
        await asyncio.sleep(0.03)
        handler.on_modified(evt_a)

        # 等满防抖时间后，队列里应恰好只有 1 条 modified 事件
        await asyncio.sleep(0.2)
        assert queue.qsize() == 1
        item = queue.get_nowait()
        assert item["type"] == "modified"
        assert item["rel_path"] == "AI/note_a.md"

        # 先 modified 再立刻 deleted → 队列里只能收到 deleted，不能再收到延迟的 modified
        note_b = tmp_path / "AI" / "note_b.md"
        evt_b = SimpleNamespace(is_directory=False, src_path=str(note_b))
        handler.on_modified(evt_b)
        await asyncio.sleep(0.02)
        handler.on_deleted(evt_b)

        await asyncio.sleep(0.2)
        assert queue.qsize() == 1
        del_item = queue.get_nowait()
        assert del_item["type"] == "deleted"
        assert del_item["rel_path"] == "AI/note_b.md"
    finally:
        handler.stop()


async def test_watcher_directory_move_and_delete_events(tmp_path: Path):
    """验证整文件夹移动/删除时：会取消旗下子文件的 pending 防抖定时器，并投递 dir_moved / dir_deleted。"""
    queue: asyncio.Queue = asyncio.Queue(maxsize=20)
    loop = asyncio.get_running_loop()
    pf = PrivacyFilter(ignore_file_path=tmp_path / "nonexistent.ragignore")

    handler = DebouncedAsyncHandler(
        queue,
        loop,
        debounce_seconds=0.15,
        vault_path=tmp_path,
        privacy=pf,
    )
    try:
        # 1. 子文件先触发 modified（排队中），紧接着父文件夹整体重命名
        child_note = tmp_path / "OldDir" / "sub.md"
        handler.on_modified(SimpleNamespace(is_directory=False, src_path=str(child_note)))
        await asyncio.sleep(0.02)

        dir_move_evt = SimpleNamespace(
            is_directory=True,
            src_path=str(tmp_path / "OldDir"),
            dest_path=str(tmp_path / "NewDir"),
        )
        handler.on_moved(dir_move_evt)

        await asyncio.sleep(0.22)
        assert queue.qsize() == 1
        move_item = queue.get_nowait()
        assert move_item == {
            "type": "dir_moved",
            "old_dir_rel_path": "OldDir",
            "new_dir_rel_path": "NewDir",
        }

        # 2. 整文件夹直接删除
        dir_del_evt = SimpleNamespace(is_directory=True, src_path=str(tmp_path / "NewDir"))
        handler.on_deleted(dir_del_evt)
        await asyncio.sleep(0.05)
        assert queue.qsize() == 1
        assert queue.get_nowait() == {"type": "dir_deleted", "dir_rel_path": "NewDir"}
    finally:
        handler.stop()


async def test_handle_file_move_fallback_when_unindexed(monkeypatch: pytest.MonkeyPatch):
    """验证刚创建尚未入库就被秒移走的新文件（move_record 返回 False）会自动兜底执行完整入库。"""
    fake_file_repo = SimpleNamespace(move_record=AsyncMock(return_value=False))
    mock_purge = AsyncMock()
    mock_process = AsyncMock()

    monkeypatch.setattr(pipeline, "_file_repo", fake_file_repo)
    monkeypatch.setattr(pipeline, "purge_file_data", mock_purge)
    monkeypatch.setattr(pipeline, "process_file_pipeline", mock_process)

    await pipeline.handle_file_move("Draft/new.md", "AI/new.md")

    mock_purge.assert_awaited_once_with("Draft/new.md")
    mock_process.assert_awaited_once_with("AI/new.md")


async def test_handle_directory_move_migrates_or_deletes_on_trash(
    tmp_path: Path,
    test_settings,
    monkeypatch: pytest.MonkeyPatch,
):
    """验证整文件夹重命名走零 Token 批量迁移，而移入 .trash/（Obsidian 删除文件夹）会批量级联清理。"""
    test_settings.OBSIDIAN_VAULT_PATH = str(tmp_path)
    monkeypatch.setattr(pipeline, "get_settings", lambda: test_settings)

    fake_file_repo = SimpleNamespace(
        list_paths_under_folder=AsyncMock(return_value=["AI/a.md", "AI/sub/b.md"]),
        get_by_path=AsyncMock(return_value={"_id": "exists"}),
    )
    mock_move = AsyncMock()
    mock_delete = AsyncMock()

    monkeypatch.setattr(pipeline, "_file_repo", fake_file_repo)
    monkeypatch.setattr(pipeline, "handle_file_move", mock_move)
    monkeypatch.setattr(pipeline, "delete_file_pipeline", mock_delete)

    # 场景 1：正常重命名文件夹 AI -> AI_Notes
    await pipeline.handle_directory_move("AI", "AI_Notes")
    assert mock_move.await_count == 2
    mock_move.assert_any_await("AI/a.md", "AI_Notes/a.md")
    mock_move.assert_any_await("AI/sub/b.md", "AI_Notes/sub/b.md")
    assert mock_delete.await_count == 0

    # 场景 2：在 Obsidian 中删除文件夹（底层为移入 .trash/AI）
    mock_move.reset_mock()
    await pipeline.handle_directory_move("AI", ".trash/AI")
    assert mock_move.await_count == 0
    assert mock_delete.await_count == 2
    mock_delete.assert_any_await("AI/a.md")
    mock_delete.assert_any_await("AI/sub/b.md")

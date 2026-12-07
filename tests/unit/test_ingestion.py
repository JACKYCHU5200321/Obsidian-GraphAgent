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
    md = "# 第一章\n" + ("向量检索原理说明。" * 40) + "\n## 1.1 子节\n父子分块内容。"
    parents1, children1 = split_markdown_parent_child(md, "AI/RAG.md")
    parents2, children2 = split_markdown_parent_child(md, "AI/RAG.md")

    assert len(parents1) == 2
    assert len(children1) >= 2
    assert [p["parent_id"] for p in parents1] == [p["parent_id"] for p in parents2]
    assert [c["child_id"] for c in children1] == [c["child_id"] for c in children2]
    # 每个子块的 parent_id 都必须能对应回父块集合
    parent_ids = {p["parent_id"] for p in parents1}
    assert all(c["parent_id"] in parent_ids for c in children1)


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

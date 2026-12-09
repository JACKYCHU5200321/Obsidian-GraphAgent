"""
入库流水线（src.ingestion.pipeline）：写侧核心，把 Markdown / PDF 笔记加工并入库。

【Phase 3 相比旧版 src/pipeline.py 的 4 大工程升级】：
1. 原子化安全覆盖（防笔记消失）：先完成全部子块 Embedding 向量计算，确认成功后再执行
   「清旧数据 + 写新数据」；即使 DashScope API 抖动报错，你的旧索引依然完好无损；
2. 统一走 Loader 策略层（MarkdownLoader / PdfLoader）：消除硬编码分支，后续扩展
   「PDF 内嵌图片提取」只需在 PdfLoader 里产出 extracted_image_paths 并在 finally 清理；
3. Qdrant payload 补齐 folder_path 字段：配合 Phase 3 的文件夹过滤检索，让学习模式选文件夹真正生效；
4. 全部数据库操作收口到 Repository（FileRepository / DocumentRepository / GraphRepository），
   不在这里写任何裸 Mongo/Qdrant 语句。
"""
import asyncio
import logging
from pathlib import Path

import dashscope
from dashscope import TextEmbedding
from openai import AsyncOpenAI
from qdrant_client.models import PointStruct

from src.core.config import get_settings
from src.core.retry import retry_async
from src.ingestion.chunker import split_markdown_parent_child
from src.ingestion.extractor import extract_triplets_with_qwen
from src.ingestion.loaders import ScannedPdfError, get_loader, is_supported_file
from src.ingestion.privacy import privacy_filter
from src.ingestion.vision import hydrate_markdown_images
from src.repositories.document_repo import DocumentRepository
from src.repositories.file_repo import FileRepository
from src.repositories.graph_repo import GraphRepository

logger = logging.getLogger(__name__)

# 默认仓储实例（方便 main.py / scan_vault.py 直接调用；测试可按需替换）
_file_repo = FileRepository()
_doc_repo = DocumentRepository()
_graph_repo = GraphRepository()

# 懒初始化并发信号量（按配置动态控制并发度，避免 import 时绑定错误的事件循环）
_ingest_semaphore: asyncio.Semaphore | None = None
_extraction_semaphore: asyncio.Semaphore | None = None


def _get_ingest_semaphore() -> asyncio.Semaphore:
    global _ingest_semaphore
    if _ingest_semaphore is None:
        _ingest_semaphore = asyncio.Semaphore(get_settings().INGEST_MAX_CONCURRENCY)
    return _ingest_semaphore


def _get_extraction_semaphore() -> asyncio.Semaphore:
    global _extraction_semaphore
    if _extraction_semaphore is None:
        _extraction_semaphore = asyncio.Semaphore(get_settings().EXTRACTION_MAX_CONCURRENCY)
    return _extraction_semaphore


async def get_embeddings(texts: list[str], batch_size: int = 10) -> list[list[float]]:
    """
    批量将文本转为向量（默认 1024 维）。

    支持两种后端（由 .env 的 EMBEDDING_BASE_URL 自动切换）：
    1. 配置了 EMBEDDING_BASE_URL（如硅基流动 https://api.siliconflow.cn/v1）→ 走纯异步 OpenAI 兼容接口；
    2. 未配置 → 回退到阿里云 DashScope 原生 TextEmbedding 接口。
    """
    if not texts:
        return []

    settings = get_settings()

    # 分支 A：第三方 OpenAI 兼容接口（如硅基流动 Qwen3-VL-Embedding-8B）
    if settings.EMBEDDING_BASE_URL.strip():
        api_key = settings.EMBEDDING_API_KEY.strip() or settings.DASHSCOPE_API_KEY
        # 第三方接口支持更大单批条数，减少请求次数以降低 RPM 限流风险
        effective_batch_size = max(batch_size, 32)
        all_embeddings: list[list[float]] = []

        async with AsyncOpenAI(
            api_key=api_key,
            base_url=settings.EMBEDDING_BASE_URL.strip(),
        ) as client:
            for i in range(0, len(texts), effective_batch_size):
                batch = texts[i : i + effective_batch_size]

                async def _embed_one_batch(b: list[str] = batch) -> list[list[float]]:
                    resp = await client.embeddings.create(
                        model=settings.EMBEDDING_MODEL,
                        input=b,
                        dimensions=settings.EMBEDDING_DIMENSION,
                    )
                    ordered = sorted(resp.data, key=lambda item: item.index)
                    return [item.embedding for item in ordered]

                # 按单批独立重试（遇到 429 限流只退避重试当前批，不浪费前面已成功的批次）
                batch_vecs = await retry_async(_embed_one_batch, max_retries=5, base_delay=2.5)
                all_embeddings.extend(batch_vecs)

        return all_embeddings

    # 分支 B：DashScope 原生接口（默认兜底）
    dashscope.api_key = settings.DASHSCOPE_API_KEY
    dashscope.base_http_api_url = settings.DASHSCOPE_BASE_HTTP_API_URL

    def _call_all_batches() -> list[list[float]]:
        all_embeddings: list[list[float]] = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = TextEmbedding.call(
                model=settings.EMBEDDING_MODEL,
                input=batch,
                dimension=settings.EMBEDDING_DIMENSION,
                api_key=settings.DASHSCOPE_API_KEY,
            )
            if resp.status_code == 200:
                all_embeddings.extend([item["embedding"] for item in resp.output["embeddings"]])
            else:
                raise RuntimeError(f"DashScope Embedding Error: <{resp.code}> {resp.message}")
        return all_embeddings

    return await retry_async(lambda: asyncio.to_thread(_call_all_batches))


async def purge_file_data(rel_path_str: str) -> None:
    """级联清除某文件的父块、向量和知识三元组。"""
    await _doc_repo.purge_by_file(rel_path_str)
    await _graph_repo.delete_by_file(rel_path_str)


def _normalize_folder(rel_path_str: str) -> str:
    """把文件的父目录规范化为 POSIX 风格字符串（根目录返回 '.'）。"""
    return str(Path(rel_path_str).parent).replace("\\", "/")


async def process_file_pipeline(rel_path_str: str) -> None:
    """
    处理单篇支持文档（.md / .pdf）的完整幂等入库流程。

    关键容错设计：
    - 隐私命中 → 级联清库并标记 ignored / 注销；
    - 扫描件 PDF → 标记 error 并告警，不静默入库空内容；
    - Embedding 先算后写 → 外部 API 抖动失败时旧数据不受损；
    - 任何异常均被捕获并标记为 error，绝不拖垮整个监听进程。
    """
    settings = get_settings()
    async with _get_ingest_semaphore():
        vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
        full_path = vault_path / rel_path_str

        if not full_path.exists() or not is_supported_file(full_path):
            return

        loader = get_loader(full_path)
        if loader is None:
            return

        # 第一层隐私拦截：物理路径命中 .ragignore → 级联清库并注销
        if privacy_filter.is_path_ignored(rel_path_str):
            await purge_file_data(rel_path_str)
            await _file_repo.delete(rel_path_str)
            return

        folder_str = _normalize_folder(rel_path_str)
        extracted_temp_images: list[Path] = []

        try:
            # 1. 通过对应 Loader 读取文档内容
            try:
                loaded_doc = await loader.load(full_path)
                raw_content = loaded_doc.content
                extracted_temp_images = list(loaded_doc.extracted_image_paths)
            except ScannedPdfError as exc:
                logger.warning("%s", exc)
                stat = full_path.stat()
                await _file_repo.upsert_status(
                    rel_path_str,
                    {
                        "file_name": full_path.name,
                        "folder_path": folder_str,
                        "file_ext": full_path.suffix.lower(),
                        "last_modified": stat.st_mtime,
                        "sync_status": "error",
                    },
                )
                return

            # 2. 第二层隐私拦截：YAML Frontmatter 命中隐私标记 → 标记 ignored 并清库
            if privacy_filter.is_frontmatter_ignored(raw_content):
                logger.info("🛡️ [Privacy Triggered] File marked private/ignored: %s", rel_path_str)
                await purge_file_data(rel_path_str)
                stat = full_path.stat()
                await _file_repo.upsert_status(
                    rel_path_str,
                    {
                        "file_name": full_path.name,
                        "folder_path": folder_str,
                        "file_ext": full_path.suffix.lower(),
                        "last_modified": stat.st_mtime,
                        "sync_status": "ignored",
                    },
                )
                return

            # 3. 标记 processing（若中途意外崩溃，下次启动扫描会自动识别并重跑）
            await _file_repo.upsert_status(rel_path_str, {"sync_status": "processing"})

            # 4. 图片多模态解析（仅修改内存文本，不改动原笔记）
            hydrated_content, has_image, vision_failed = await hydrate_markdown_images(
                raw_content,
                full_path,
                vault_path,
            )

            # 5. 父子两级切块
            parents, children = split_markdown_parent_child(hydrated_content, rel_path_str)
            if not parents:
                stat = full_path.stat()
                await _file_repo.upsert_status(
                    rel_path_str,
                    {
                        "file_name": full_path.name,
                        "folder_path": folder_str,
                        "file_ext": full_path.suffix.lower(),
                        "last_modified": stat.st_mtime,
                        "sync_status": "synced",
                    },
                )
                return

            # 6. 【核心可靠性升级】先算完所有子块向量，成功后再原子替换旧数据！
            #    这样如果 Embedding API 挂了，旧索引完好无损，不会出现笔记从知识库短暂消失的问题。
            child_texts = [c["child_content"] for c in children]
            vectors = await get_embeddings(child_texts)

            points = [
                PointStruct(
                    id=child["child_id"],
                    vector=vec,
                    payload={
                        "parent_id": child["parent_id"],
                        "source_file": child["source_file"],
                        "folder_path": folder_str,
                        "child_content": child["child_content"],
                        "has_image": has_image or loaded_doc.has_embedded_images,
                    },
                )
                for child, vec in zip(children, vectors, strict=True)
            ]

            await _doc_repo.replace_file_chunks(rel_path_str, parents, points)

            # 7. 并行抽取知识三元组（受 EXTRACTION_MAX_CONCURRENCY 限流）
            ext_sem = _get_extraction_semaphore()

            async def _extract_one(parent_doc: dict):
                async with ext_sem:
                    return await extract_triplets_with_qwen(parent_doc["full_context"])

            results = await asyncio.gather(*[_extract_one(p) for p in parents])

            all_edges = []
            extraction_failed = False
            for triplets in results:
                if triplets is None:
                    extraction_failed = True
                    continue
                for t in triplets:
                    if t.get("source") and t.get("target") and t.get("relation"):
                        all_edges.append(
                            {
                                "source_node": str(t["source"]).strip(),
                                "relation": str(t["relation"]).strip(),
                                "target_node": str(t["target"]).strip(),
                                "from_file": rel_path_str,
                                "folder": folder_str,
                            }
                        )

            # 仅当抽取正常或有新边产出时才覆盖旧边；若全部抽取失败则保留原图谱边不被清空
            if all_edges or not extraction_failed:
                await _graph_repo.replace_edges_for_file(rel_path_str, all_edges)
                if all_edges:
                    logger.info("Solidified %d knowledge edges for: %s", len(all_edges), rel_path_str)
            else:
                logger.warning("Triplet extraction failed for all parents, preserving existing edges: %s", rel_path_str)

            # 8. 回写最终同步状态（视觉或三元组有部分失败 → partial，否则 synced）
            if not full_path.exists():
                logger.warning("File deleted during processing, skip status update: %s", rel_path_str)
                return

            stat = full_path.stat()
            status = "partial" if (vision_failed or extraction_failed) else "synced"
            await _file_repo.upsert_status(
                rel_path_str,
                {
                    "file_name": full_path.name,
                    "folder_path": folder_str,
                    "file_ext": full_path.suffix.lower(),
                    "last_modified": stat.st_mtime,
                    "sync_status": status,
                },
            )
            logger.info("Successfully processed (%s): %s", status, rel_path_str)

        except Exception as exc:
            logger.error("Error processing %s: %s", rel_path_str, exc, exc_info=True)
            await _file_repo.upsert_status(rel_path_str, {"sync_status": "error"})
        finally:
            # 无论成功或失败，立即清理 Loader 产出的临时图片文件（绝不残留占磁盘）
            for tmp_img in extracted_temp_images:
                try:
                    tmp_img.unlink(missing_ok=True)
                except OSError:
                    pass


async def delete_file_pipeline(rel_path_str: str) -> None:
    """处理笔记删除：注销注册表并级联清理全部检索数据。"""
    logger.info("Cleaning up deleted file: %s", rel_path_str)
    await _file_repo.delete(rel_path_str)
    await purge_file_data(rel_path_str)


async def handle_file_move(old_rel_path: str, new_rel_path: str) -> None:
    """
    处理单篇文件移动/重命名：
    1. 若新路径落入隐私黑名单 → 直接清理旧索引；
    2. 若旧记录已入库 → 仅更新 4 张表的路径指针（零模型 Token 开销）；
    3. 兜底：若文件刚创建还没来得及入库就被秒移走（旧记录不存在）→ 按新路径完整入库，绝不漏掉。
    """
    logger.info("🔄 File move detected: %s -> %s", old_rel_path, new_rel_path)

    if privacy_filter.is_path_ignored(new_rel_path):
        await delete_file_pipeline(old_rel_path)
        return

    new_folder = _normalize_folder(new_rel_path)
    new_name = Path(new_rel_path).name

    moved_ok = await _file_repo.move_record(old_rel_path, new_rel_path, new_name, new_folder)
    if moved_ok:
        await _doc_repo.update_file_path(old_rel_path, new_rel_path, new_folder)
        await _graph_repo.update_file_path(old_rel_path, new_rel_path, new_folder)
        logger.info("Successfully synchronized paths for moved file: %s", new_name)
    else:
        logger.info("Old record not found for %s (moved before indexing), indexing new path: %s", old_rel_path, new_rel_path)
        await purge_file_data(old_rel_path)
        await process_file_pipeline(new_rel_path)


async def handle_directory_delete(dir_rel_path: str) -> None:
    """处理整文件夹删除：找出该目录下所有已注册笔记并逐一清理。"""
    clean_dir = dir_rel_path.strip().strip("/")
    if not clean_dir:
        return

    matched_files = await _file_repo.list_paths_under_folder(clean_dir)
    if not matched_files:
        return

    logger.info("🗑 Directory delete detected: %s (cleaning %d files)", clean_dir, len(matched_files))
    for rel_path in matched_files:
        await delete_file_pipeline(rel_path)


async def handle_directory_move(old_dir_rel_path: str, new_dir_rel_path: str) -> None:
    """
    处理整文件夹重命名或跨目录拖拽（含 Obsidian 右键删除文件夹移入 .trash/）：
    1. 对已在库里的子文件：若新路径命中隐私区（如 .trash/ 或 Private/）则级联删除，否则零 Token 批量改指针；
    2. 对磁盘新目录下尚未注册的合规文件（例如整个文件夹从 Private/ 移出，或含未及入库的新文件）补齐入库。
    """
    old_dir = old_dir_rel_path.strip().strip("/")
    new_dir = new_dir_rel_path.strip().strip("/")
    if not old_dir or not new_dir:
        return

    logger.info("📁 Directory move detected: %s -> %s", old_dir, new_dir)

    # 1. 迁移或清理已注册的旧子文件
    registered_children = await _file_repo.list_paths_under_folder(old_dir)
    prefix_len = len(old_dir) + 1
    for old_file in registered_children:
        sub_rel = old_file[prefix_len:]
        new_file = f"{new_dir}/{sub_rel}"
        if privacy_filter.is_path_ignored(new_file):
            await delete_file_pipeline(old_file)
        else:
            await handle_file_move(old_file, new_file)

    # 2. 扫描磁盘新目录：若存在尚未注册且不在隐私黑名单里的文件（如从隐私区移出），自动补齐入库
    vault_path = Path(get_settings().OBSIDIAN_VAULT_PATH)
    target_dir_full = vault_path / new_dir
    if target_dir_full.exists() and target_dir_full.is_dir():
        for file_path in target_dir_full.rglob("*"):
            if not file_path.is_file() or not is_supported_file(file_path):
                continue
            rel_path = file_path.relative_to(vault_path).as_posix()
            if privacy_filter.is_path_ignored(rel_path):
                continue
            existing = await _file_repo.get_by_path(rel_path)
            if existing is None:
                await process_file_pipeline(rel_path)


async def incremental_scan_vault() -> None:
    """
    启动时增量扫描：
    1. 扫描所有支持后缀的本地文件（.md / .pdf），mtime 未变且 synced/ignored 的跳过，其余重跑；
    2. 清理磁盘上已不存在的离线删除文件。
    """
    settings = get_settings()
    vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
    if not vault_path.exists():
        logger.warning("Vault path not found, skip incremental scan: %s", vault_path)
        return

    processed = skipped = cleaned = 0
    all_files = [p for p in vault_path.rglob("*") if p.is_file() and is_supported_file(p)]

    for file_path in all_files:
        rel_path = file_path.relative_to(vault_path).as_posix()

        if privacy_filter.is_path_ignored(rel_path):
            skipped += 1
            continue

        stat = file_path.stat()
        existing = await _file_repo.get_by_path(rel_path)
        if existing and existing.get("last_modified") == stat.st_mtime:
            if existing.get("sync_status") in ("synced", "ignored"):
                skipped += 1
                continue

        logger.info("↻ Re-indexing: %s", rel_path)
        await process_file_pipeline(rel_path)
        processed += 1

    # 离线删除 & 新增 .ragignore 规则清理：磁盘已不存在或现已命中路径黑名单的旧记录统一级联清除
    registered_paths = await _file_repo.list_all_paths()
    for rel_path in registered_paths:
        if not (vault_path / rel_path).exists() or privacy_filter.is_path_ignored(rel_path):
            logger.info("🗑 Cleaning deleted or newly-ignored file: %s", rel_path)
            await delete_file_pipeline(rel_path)
            cleaned += 1

    logger.info(
        "Incremental scan done: %d re-indexed, %d skipped, %d cleaned",
        processed,
        skipped,
        cleaned,
    )

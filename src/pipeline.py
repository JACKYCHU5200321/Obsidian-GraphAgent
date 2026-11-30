"""
入库流水线（ingestion pipeline）：把 vault 里的 Markdown 笔记加工成可检索的数据。

本模块是系统的「写」侧核心，负责：
1. 文本向量化（text-embedding-v3，1024 维）；
2. 父子两级切块后写入 MongoDB（父块原文）与 Qdrant（子块向量）；
3. 抽取知识三元组写入 knowledge_edges（GraphRAG 的边）；
4. 处理文件的新增 / 修改 / 删除 / 移动事件；
5. 启动时增量扫描，补齐离线期间的改动。

所有外部 LLM 调用（向量化、三元组抽取、图片解析）都通过 GLOBAL_SEMAPHORE 限流，
避免大量文件同时触发外部 API 导致限流或内存占用过高。
"""
import asyncio
import logging
from pathlib import Path
import aiofiles
import dashscope
from dashscope import TextEmbedding
from qdrant_client.models import PointStruct, Filter, FieldCondition, MatchValue
from src.config import settings
from src.db import file_registry, qdrant_client, COLLECTION_NAME, document_parents, knowledge_edges
from src.vision import hydrate_markdown_images
from src.chunker import split_markdown_parent_child
from src.privacy import privacy_filter
from src.extractor import extract_triplets_with_qwen
from src.retry import retry_async

logger = logging.getLogger(__name__)

# 配置 DashScope 全局端点与密钥（向量化、三元组抽取、图片解析都走阿里云 DashScope）
dashscope.api_key = settings.DASHSCOPE_API_KEY
dashscope.base_http_api_url = settings.DASHSCOPE_BASE_HTTP_API_URL

# 全局并发信号量：限制同时进行的入库任务数，防止并发过高打爆 API 或占满内存
GLOBAL_SEMAPHORE = asyncio.Semaphore(10)

# 三元组抽取并发信号量：限制同时进行的抽取调用数，避免并发过高触发免费额度限速
EXTRACTION_SEMAPHORE = asyncio.Semaphore(5)

async def get_embeddings(texts: list[str], batch_size: int = 10) -> list[list[float]]:
    """把一批文本转成 1024 维向量。

    两个关键点：
    - DashScope 单次 embedding 请求上限为 10 条，所以按 batch_size 分批调用；
    - TextEmbedding 是同步阻塞 API，用 asyncio.to_thread 丢到线程池执行，避免卡住事件循环。
    """
    if not texts:
        return []

    def _call_all_batches():
        all_embeddings = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = TextEmbedding.call(
                model=settings.EMBEDDING_MODEL,
                input=batch,
                dimension=1024,
                api_key=settings.DASHSCOPE_API_KEY
            )
            if resp.status_code == 200:
                all_embeddings.extend([item["embedding"] for item in resp.output["embeddings"]])
            else:
                # 单个 batch 失败就整体抛错，让上层把文件标记为 error，避免写入「缺了一部分」的向量
                raise RuntimeError(f"DashScope Embedding Error: <{resp.code}> {resp.message}")
        return all_embeddings

    # 用 retry_async 包裹：外部调用抖动时自动重试，重试耗尽才真正抛错
    return await retry_async(lambda: asyncio.to_thread(_call_all_batches))

async def purge_file_data(rel_path_str: str):
    """级联删除某文件的所有检索数据（父块、三元组、向量）。

    入库前先调用本函数清空旧数据，是「幂等重写」的基石——重复处理同一文件不会产生重复数据。
    """
    await document_parents.delete_many({"source_file": rel_path_str})
    await knowledge_edges.delete_many({"from_file": rel_path_str})
    await qdrant_client.delete(
        collection_name=COLLECTION_NAME,
        points_selector=Filter(
            must=[FieldCondition(key="source_file", match=MatchValue(value=rel_path_str))]
        )
    )

async def process_file_pipeline(rel_path_str: str):
    """处理单篇 Markdown 入库的完整流程（幂等，可安全重复调用）。

    流程：读文件 → 双层隐私拦截 → 图片 AI 解析 → 父子切块 → 清理旧数据 → 写父块/向量/三元组 → 标记 synced。
    任何一步抛错都会把文件标记为 error，不会漏掉、也不会让进程崩溃。
    """
    async with GLOBAL_SEMAPHORE:
        vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
        full_path = vault_path / rel_path_str

        # 非 .md 或文件已不存在：直接跳过
        if not full_path.exists() or full_path.suffix.lower() != ".md":
            return

        # 第一层隐私拦截：物理路径命中 .ragignore → 级联清数据并从注册表注销
        if privacy_filter.is_path_ignored(rel_path_str):
            await purge_file_data(rel_path_str)
            await file_registry.delete_one({"_id": rel_path_str})
            return

        try:
            # 1. 异步读取 Markdown 内容（errors="ignore" 容忍个别编码坏字节）
            async with aiofiles.open(full_path, mode="r", encoding="utf-8", errors="ignore") as f:
                raw_content = await f.read()

            # 2. 第二层隐私拦截：YAML Frontmatter 命中 private / rag:ignore → 标记 ignored 并清数据
            if privacy_filter.is_frontmatter_ignored(raw_content):
                logger.info(f"🛡️ [Privacy Triggered] File marked private/ignored: {rel_path_str}")
                await purge_file_data(rel_path_str)

                stat = full_path.stat()
                await file_registry.update_one(
                    {"_id": rel_path_str},
                    {
                        "$set": {
                            "file_name": full_path.name,
                            "folder_path": str(Path(rel_path_str).parent).replace("\\", "/"),
                            "file_ext": full_path.suffix,
                            "last_modified": stat.st_mtime,
                            "sync_status": "ignored"
                        }
                    },
                    upsert=True
                )
                return

            # 3. 标记 processing（配合启动扫描的恢复逻辑：若中途崩溃，下次启动会重新处理）
            await file_registry.update_one(
                {"_id": rel_path_str},
                {"$set": {"sync_status": "processing"}},
                upsert=True
            )

            # 4. 图片 AI 解析：把笔记里的图片转成文字描述注入正文（只改内存，不写回原文件）
            hydrated_content, has_image, vision_failed = await hydrate_markdown_images(raw_content, full_path, vault_path)

            # 5. 父子切块：父块按标题（大上下文）、子块 300 字（精准检索）
            parents, children = split_markdown_parent_child(hydrated_content, rel_path_str)
            if not parents:
                # 空笔记：无内容可切，直接标记 synced
                await file_registry.update_one({"_id": rel_path_str}, {"$set": {"sync_status": "synced"}})
                return

            # 6. 先清理旧数据再写入（幂等关键：重复入库不产生重复数据）
            await purge_file_data(rel_path_str)

            # 父块存 MongoDB（纯原文，不向量化）
            await document_parents.insert_many(parents)

            # 子块向量化后存 Qdrant（payload 带 parent_id 指针，检索时能回捞父块原文）
            child_texts = [c["child_content"] for c in children]
            vectors = await get_embeddings(child_texts)

            points = [
                PointStruct(
                    id=child["child_id"],
                    vector=vec,
                    payload={
                        "parent_id": child["parent_id"],
                        "source_file": child["source_file"],
                        "child_content": child["child_content"],
                        "has_image": has_image
                    }
                )
                for child, vec in zip(children, vectors)
            ]
            await qdrant_client.upsert(collection_name=COLLECTION_NAME, points=points)

            # 7. 并行抽取知识三元组（GraphRAG 的边），受信号量约束避免打爆 API
            folder_str = str(Path(rel_path_str).parent).replace("\\", "/")

            async def _extract_one(p):
                async with EXTRACTION_SEMAPHORE:
                    return await extract_triplets_with_qwen(p["full_context"])

            results = await asyncio.gather(*[_extract_one(p) for p in parents])

            all_edges = []
            extraction_failed = False
            for triplets in results:
                if triplets is None:
                    extraction_failed = True  # 重试耗尽仍失败，标记为部分失败
                    continue
                for t in triplets:
                    # 只保留三要素（source/relation/target）齐全的三元组
                    if t.get("source") and t.get("target") and t.get("relation"):
                        all_edges.append({
                            "source_node": str(t["source"]).strip(),
                            "relation": str(t["relation"]).strip(),
                            "target_node": str(t["target"]).strip(),
                            "from_file": rel_path_str,
                            "folder": folder_str
                        })

            if all_edges:
                await knowledge_edges.insert_many(all_edges)
                logger.info(f"Solidified {len(all_edges)} knowledge edges for: {rel_path_str}")

            # 8. 标记状态：抽取/视觉有部分失败 → partial（下次扫描会重跑补齐），否则 synced
            if not full_path.exists():
                # 文件在入库过程中被删除了：交给删除事件清理，这里直接跳过，不报错
                logger.warning(f"File deleted during processing, skip status update: {rel_path_str}")
                return
            stat = full_path.stat()
            status = "partial" if (vision_failed or extraction_failed) else "synced"
            await file_registry.update_one(
                {"_id": rel_path_str},
                {
                    "$set": {
                        "file_name": full_path.name,
                        "folder_path": folder_str,
                        "file_ext": full_path.suffix,
                        "last_modified": stat.st_mtime,
                        "sync_status": status
                    }
                },
                upsert=True
            )
            logger.info(f"Successfully processed and synced: {rel_path_str}")

        except Exception as e:
            # 出错不崩溃整个进程，只把这个文件标记为 error，方便排查与后续重试
            logger.error(f"Error processing {rel_path_str}: {e}", exc_info=True)
            await file_registry.update_one(
                {"_id": rel_path_str},
                {"$set": {"sync_status": "error"}},
                upsert=True
            )

async def delete_file_pipeline(rel_path_str: str):
    """处理笔记删除：从注册表注销 + 级联清掉它的所有检索数据。"""
    logger.info(f"Cleaning up deleted file: {rel_path_str}")
    await file_registry.delete_one({"_id": rel_path_str})
    await purge_file_data(rel_path_str)

async def handle_file_move(old_rel_path: str, new_rel_path: str):
    """处理文件移动/重命名：只做数据库指针的原子更新，零模型开销（不重新向量化）。

    原理：文件内容没变，只是路径变了，所以把各存储里的 source_file 从旧路径批量改成新路径即可。
    """
    logger.info(f"🔄 File move detected: {old_rel_path} -> {new_rel_path}")
    new_folder = str(Path(new_rel_path).parent).replace("\\", "/")
    new_file_name = Path(new_rel_path).name

    # A. 更新 MongoDB 文件注册表：删旧记录、按新路径重新插入
    old_doc = await file_registry.find_one({"_id": old_rel_path})
    if old_doc:
        await file_registry.delete_one({"_id": old_rel_path})
        old_doc["_id"] = new_rel_path
        old_doc["file_name"] = new_file_name
        old_doc["folder_path"] = new_folder
        await file_registry.insert_one(old_doc)

    # B. 父块原文的 source_file 批量改成新路径
    await document_parents.update_many(
        {"source_file": old_rel_path},
        {"$set": {"source_file": new_rel_path}}
    )

    # C. 知识三元组的 from_file 与 folder 批量更新
    await knowledge_edges.update_many(
        {"from_file": old_rel_path},
        {"$set": {"from_file": new_rel_path, "folder": new_folder}}
    )

    # D. Qdrant 向量 payload 里的 source_file 批量更新
    await qdrant_client.set_payload(
        collection_name=COLLECTION_NAME,
        payload={"source_file": new_rel_path},
        points=Filter(
            must=[FieldCondition(key="source_file", match=MatchValue(value=old_rel_path))]
        )
    )
    logger.info(f"Successfully synchronized paths for moved file: {new_file_name}")

async def incremental_scan_vault() -> None:
    """启动时增量扫描：补齐「离线期间」的改动，并恢复崩溃残留的 processing 状态。

    分两遍：
    1. 遍历磁盘现有 .md，mtime 没变且已 synced/ignored 的跳过，其余（新增/修改/卡 processing）重新入库；
    2. 遍历注册表，磁盘上已不存在的文件视为「离线删除」，级联清理。

    注意：调用方应先启动 Watcher 再调用本函数，这样扫描期间的改动会被监听器捕获，不会漏。
    """
    vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
    if not vault_path.exists():
        logger.warning(f"Vault path not found, skip incremental scan: {vault_path}")
        return

    processed = skipped = cleaned = 0
    for file_path in vault_path.rglob("*.md"):
        rel_path = file_path.relative_to(vault_path).as_posix()

        # 第一层：物理路径拦截（.ragignore 目录直接跳过，不进注册表）
        if privacy_filter.is_path_ignored(rel_path):
            skipped += 1
            continue

        # 增量判断：mtime 没变且已 synced/ignored 的跳过；否则重新入库
        stat = file_path.stat()
        existing = await file_registry.find_one({"_id": rel_path})
        if existing and existing.get("last_modified") == stat.st_mtime:
            if existing.get("sync_status") in ("synced", "ignored"):
                skipped += 1
                continue

        logger.info(f"↻ Re-indexing: {rel_path}")
        await process_file_pipeline(rel_path)
        processed += 1

    # 第二遍：检测离线删除（先收集再统一清理，避免边遍历边改游标）
    offline_deleted = []
    async for doc in file_registry.find({}):
        rel_path = doc["_id"]
        if not (vault_path / rel_path).exists():
            offline_deleted.append(rel_path)
    for rel_path in offline_deleted:
        logger.info(f"🗑 Cleaning offline-deleted file: {rel_path}")
        await delete_file_pipeline(rel_path)
        cleaned += 1

    logger.info(f"Incremental scan done: {processed} re-indexed, {skipped} skipped, {cleaned} cleaned")

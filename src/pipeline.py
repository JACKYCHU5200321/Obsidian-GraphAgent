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

logger = logging.getLogger(__name__)

# 配置 DashScope 全局端点与密钥
dashscope.api_key = settings.DASHSCOPE_API_KEY
dashscope.base_http_api_url = settings.DASHSCOPE_BASE_HTTP_API_URL

GLOBAL_SEMAPHORE = asyncio.Semaphore(10)

async def get_embeddings(texts: list[str], batch_size: int = 10) -> list[list[float]]:
    """分批调用 text-embedding-v3 生成 1024 维向量（DashScope 单次请求上限为 10 条）"""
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
                raise RuntimeError(f"DashScope Embedding Error: <{resp.code}> {resp.message}")
        return all_embeddings

    return await asyncio.to_thread(_call_all_batches)

async def purge_file_data(rel_path_str: str):
    """级联清理文件对应的向量、父块及图关系三元组"""
    await document_parents.delete_many({"source_file": rel_path_str})
    await knowledge_edges.delete_many({"from_file": rel_path_str})
    await qdrant_client.delete(
        collection_name=COLLECTION_NAME,
        points_selector=Filter(
            must=[FieldCondition(key="source_file", match=MatchValue(value=rel_path_str))]
        )
    )

async def process_file_pipeline(rel_path_str: str):
    async with GLOBAL_SEMAPHORE:
        """处理单篇 Markdown 入库的核心流程"""
        vault_path = Path(settings.OBSIDIAN_VAULT_PATH)
        full_path = vault_path / rel_path_str

        if not full_path.exists() or full_path.suffix.lower() != ".md":
            return

        # 第一层：物理路径拦截
        if privacy_filter.is_path_ignored(rel_path_str):
            await purge_file_data(rel_path_str)
            await file_registry.delete_one({"_id": rel_path_str})
            return

        try:
            # 1. 异步读取 Markdown 内容
            async with aiofiles.open(full_path, mode="r", encoding="utf-8", errors="ignore") as f:
                raw_content = await f.read()

            # 第二层：YAML Frontmatter 拦截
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

            # 2. 标记 processing 状态
            await file_registry.update_one(
                {"_id": rel_path_str},
                {"$set": {"sync_status": "processing"}},
                upsert=True
            )

            # 3. 内存多模态解析注入
            hydrated_content, has_image = await hydrate_markdown_images(raw_content, full_path, vault_path)

            # 4. 父子切块
            parents, children = split_markdown_parent_child(hydrated_content, rel_path_str)
            if not parents:
                await file_registry.update_one({"_id": rel_path_str}, {"$set": {"sync_status": "synced"}})
                return

            # 5. 清理旧数据并重新入库（保证幂等）
            await purge_file_data(rel_path_str)

            # 写入 MongoDB Parent 块
            await document_parents.insert_many(parents)

            # 向量化 Child 块并写入 Qdrant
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

            # 6. 【Phase 3 新增】提取知识三元组并持久化至 knowledge_edges
            folder_str = str(Path(rel_path_str).parent).replace("\\", "/")
            all_edges = []
            for p in parents:
                triplets = await extract_triplets_with_qwen(p["full_context"])
                for t in triplets:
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

            # 7. 更新 MongoDB 文件注册表状态为 synced
            stat = full_path.stat()
            await file_registry.update_one(
                {"_id": rel_path_str},
                {
                    "$set": {
                        "file_name": full_path.name,
                        "folder_path": folder_str,
                        "file_ext": full_path.suffix,
                        "last_modified": stat.st_mtime,
                        "sync_status": "synced"
                    }
                },
                upsert=True
            )
            logger.info(f"Successfully processed and synced: {rel_path_str}")

        except Exception as e:
            logger.error(f"Error processing {rel_path_str}: {e}", exc_info=True)
            await file_registry.update_one(
                {"_id": rel_path_str},
                {"$set": {"sync_status": "error"}},
                upsert=True
            )

async def delete_file_pipeline(rel_path_str: str):
    """处理笔记删除事件"""
    logger.info(f"Cleaning up deleted file: {rel_path_str}")
    await file_registry.delete_one({"_id": rel_path_str})
    await purge_file_data(rel_path_str)

async def handle_file_move(old_rel_path: str, new_rel_path: str):
    """【Phase 3 新增】文件移动/重命名：仅执行原子数据库 Update，零模型开销"""
    logger.info(f"🔄 File move detected: {old_rel_path} -> {new_rel_path}")
    new_folder = str(Path(new_rel_path).parent).replace("\\", "/")
    new_file_name = Path(new_rel_path).name

    # A. 更新 MongoDB 文件注册表 (file_registry)
    old_doc = await file_registry.find_one({"_id": old_rel_path})
    if old_doc:
        await file_registry.delete_one({"_id": old_rel_path})
        old_doc["_id"] = new_rel_path
        old_doc["file_name"] = new_file_name
        old_doc["folder_path"] = new_folder
        await file_registry.insert_one(old_doc)

    # B. 批量修改 Parent 原文中的 source_file
    await document_parents.update_many(
        {"source_file": old_rel_path},
        {"$set": {"source_file": new_rel_path}}
    )

    # C. 批量更新知识图谱的 from_file 与 folder
    await knowledge_edges.update_many(
        {"from_file": old_rel_path},
        {"$set": {"from_file": new_rel_path, "folder": new_folder}}
    )

    # D. 批量更新 Qdrant Payload 中的 source_file
    await qdrant_client.set_payload(
        collection_name=COLLECTION_NAME,
        payload={"source_file": new_rel_path},
        points=Filter(
            must=[FieldCondition(key="source_file", match=MatchValue(value=old_rel_path))]
        )
    )
    logger.info(f"Successfully synchronized paths for moved file: {new_file_name}")
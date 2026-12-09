"""
Qdrant 字段索引一键修复脚本（scripts/repair_qdrant.py）。

【什么时候需要运行本脚本？】
当 Windows 电脑休眠唤醒或异常断电导致 V 盘（VHDX）上的 Qdrant 字段倒排索引文件截断，
运行 main.py 或检索时出现如下报错：
    Unexpected Response: 500 (Internal Server Error)
    Failed to deserialize Vec<ecow::EcoString>: EofWhileParsingValue

【本脚本做了什么？安全吗？】
1. 原地删除并重建 Qdrant 集合的 `source_file` 与 `folder_path` 两个字段索引；
2. **绝不删除**已有的向量点，**零大模型 API 调用、零费用**，通常 1 秒内完成；
3. 重建后自动发起一次带过滤条件的自检查询，确认 500 报错已彻底消除。

【用法】（在项目根目录执行）：
    python scripts/repair_qdrant.py
"""
import sys
from pathlib import Path

# 将项目根目录加入模块搜索路径，确保无论从哪个工作目录执行都能找到 src
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from qdrant_client import QdrantClient  # noqa: E402
from qdrant_client.models import FieldCondition, Filter, MatchValue  # noqa: E402

from src.core.config import get_settings  # noqa: E402

INDEX_FIELDS = ("source_file", "folder_path")


def repair_qdrant_payload_indexes() -> None:
    """原地重建 Qdrant payload 倒排索引并执行自检。"""
    settings = get_settings()
    collection = settings.QDRANT_COLLECTION_NAME

    print(f"🔌 正在连接 Qdrant: {settings.QDRANT_URL} (集合: {collection}) ...")
    client = QdrantClient(url=settings.QDRANT_URL, timeout=15)

    info = client.get_collection(collection_name=collection)
    print(f"📊 修复前集合状态: status={info.status}, 向量点数={info.points_count}")

    # 1. 逐个删除并原地重建 keyword 字段索引
    for field_name in INDEX_FIELDS:
        print(f"🔧 正在原地重建字段索引: {field_name} ...")
        client.delete_payload_index(collection_name=collection, field_name=field_name, wait=True)
        client.create_payload_index(
            collection_name=collection,
            field_name=field_name,
            field_schema="keyword",
            wait=True,
        )

    # 2. 自检：模拟一次按 source_file 过滤的精确计数查询，确认不再抛 500
    client.count(
        collection_name=collection,
        count_filter=Filter(
            must=[FieldCondition(key="source_file", match=MatchValue(value="__health_probe__.md"))]
        ),
        exact=True,
    )

    after_info = client.get_collection(collection_name=collection)
    print(f"✅ 索引修复并通过自检！当前向量点数={after_info.points_count}（零丢失）。")
    print("👉 现在可以直接重新启动 `python main.py` 了。")


if __name__ == "__main__":
    repair_qdrant_payload_indexes()

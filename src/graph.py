import networkx as nx
import logging
from src.db import knowledge_edges

logger = logging.getLogger(__name__)

async def build_and_analyze_subgraph(folder: str | None = None, selected_files: list[str] | None = None) -> str:
    """从 MongoDB 读取指定范围的三元组，使用 NetworkX 计算拓扑特征并输出提示文本"""
    query = {}
    if selected_files:
        query["from_file"] = {"$in": selected_files}
    elif folder and folder.strip():
        # 支持对子文件夹的前缀正则匹配
        query["folder"] = {"$regex": f"^{folder}"}

    cursor = knowledge_edges.find(query)
    edges = await cursor.to_list(length=2000)

    if not edges:
        return "未在选定范围内检测到任何知识图谱关联。请确认笔记中是否包含实体关系，或先执行入库扫描。"

    # 1. 内存构建 NetworkX 无向图
    G = nx.Graph()
    for e in edges:
        u, v, rel = e["source_node"], e["target_node"], e["relation"]
        G.add_edge(u, v, relation=rel, file=e["from_file"])

    num_nodes = G.number_of_nodes()
    num_edges = G.number_of_edges()

    # 2. 计算度中心度 (Degree Centrality) -> 识别核心概念
    centrality = nx.degree_centrality(G)
    sorted_nodes = sorted(centrality.items(), key=lambda x: x[1], reverse=True)
    top_core_concepts = [f"**{node}** (连接度: {G.degree(node)})" for node, _ in sorted_nodes[:7]]

    # 3. 连通分量与孤岛分析 (Connected Components)
    components = list(nx.connected_components(G))
    components.sort(key=len, reverse=True)

    isolated_subgraphs = []
    for comp in components[1:]:  # 排除最大主体连通块
        if len(comp) <= 4:
            isolated_subgraphs.append(" - ".join(list(comp)))

    # 4. 提取核心关系链摘要
    key_relations = []
    for u, v, data in list(G.edges(data=True))[:15]:
        key_relations.append(f"- [[{u}]] --({data.get('relation', '关联')})--> [[{v}]] (来源: {data.get('file')})")

    # 5. 组装交给 DeepSeek 的结构化上下文
    context_report = f"""
### 📊 本地知识库图谱拓扑简报
- **统计范围**: 实体数量: {num_nodes} 个, 关联维度: {num_edges} 条, 连通网络分支数: {len(components)} 个
- **核心枢纽概念 (Top Core)**: {', '.join(top_core_concepts) if top_core_concepts else '无'}
- **知识游离/孤岛群 (待整合)**:
{chr(10).join([f"  * [孤岛节点]: {iso}" for iso in isolated_subgraphs[:5]]) if isolated_subgraphs else "  * 当前网络连通良好，无明显孤立概念"}

### 🔗 典型知识关系链切片:
{chr(10).join(key_relations)}
"""
    return context_report
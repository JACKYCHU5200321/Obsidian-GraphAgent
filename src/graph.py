"""
轻量 GraphRAG 的图谱分析：把知识三元组在内存里建成图，用 NetworkX 算拓扑特征。

产出「拓扑简报」交给 DeepSeek 做整理 / 双链建议，核心看两个指标：
- 度中心度（Degree Centrality）：找出连接最多的「核心枢纽概念」；
- 连通分量（Connected Components）：找出没人连的「孤岛」，即待整理的知识点。

刻意不用 Neo4j：图规模小，三元组存 MongoDB + 本地 NetworkX 计算足够，零额外部署、零成本。
"""
import networkx as nx
import logging
from src.db import knowledge_edges

logger = logging.getLogger(__name__)

async def build_and_analyze_subgraph(folder: str | None = None, selected_files: list[str] | None = None) -> str:
    """从 MongoDB 读取指定范围的三元组，用 NetworkX 算拓扑，输出给 DeepSeek 的结构化简报。"""
    # 构造查询：优先按选定文件过滤，其次按文件夹前缀正则匹配（支持子文件夹）
    query = {}
    if selected_files:
        query["from_file"] = {"$in": selected_files}
    elif folder and folder.strip():
        query["folder"] = {"$regex": f"^{folder}"}

    cursor = knowledge_edges.find(query)
    edges = await cursor.to_list(length=2000)

    if not edges:
        return "未在选定范围内检测到任何知识图谱关联。请确认笔记中是否包含实体关系，或先执行入库扫描。"

    # 1. 内存建无向图：实体是节点，三元组关系是边
    G = nx.Graph()
    for e in edges:
        u, v, rel = e["source_node"], e["target_node"], e["relation"]
        G.add_edge(u, v, relation=rel, file=e["from_file"])

    num_nodes = G.number_of_nodes()
    num_edges = G.number_of_edges()

    # 2. 度中心度 → 识别核心概念（连接越多的节点越「枢纽」）
    centrality = nx.degree_centrality(G)
    sorted_nodes = sorted(centrality.items(), key=lambda x: x[1], reverse=True)
    top_core_concepts = [f"**{node}** (连接度: {G.degree(node)})" for node, _ in sorted_nodes[:7]]

    # 3. 连通分量 → 孤岛分析（排除最大主连通块后，剩下 <=4 个节点的小块视为待整合的孤岛）
    components = list(nx.connected_components(G))
    components.sort(key=len, reverse=True)

    isolated_subgraphs = []
    for comp in components[1:]:  # 跳过最大的那个主体连通块
        if len(comp) <= 4:
            isolated_subgraphs.append(" - ".join(list(comp)))

    # 4. 抽取核心关系链摘要（最多 15 条，用 Obsidian 双链语法 [[x]] 展示）
    key_relations = []
    for u, v, data in list(G.edges(data=True))[:15]:
        key_relations.append(f"- [[{u}]] --({data.get('relation', '关联')})--> [[{v}]] (来源: {data.get('file')})")

    # 5. 组装成结构化简报交给 DeepSeek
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

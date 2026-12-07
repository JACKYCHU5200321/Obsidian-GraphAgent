"""
轻量 GraphRAG 图谱拓扑分析模块（src.agent.graph_analyzer）。

作用：从 GraphRepository 读取指定范围的知识三元组，在内存中用 NetworkX 建图并计算：
- 度中心度（Degree Centrality）：识别连接最多的核心枢纽概念；
- 连通分量（Connected Components）：识别未与主干连通的知识孤岛；
输出结构化简报，交给整理模式节点（organize_agent）生成双链整理建议。
"""
import logging

import networkx as nx

from src.repositories.graph_repo import GraphRepository

logger = logging.getLogger(__name__)


async def build_and_analyze_subgraph(
    *,
    folder: str | None = None,
    selected_files: list[str] | None = None,
    graph_repo: GraphRepository | None = None,
) -> str:
    """读取选定范围的知识边并生成 NetworkX 拓扑简报。"""
    repo = graph_repo or GraphRepository()
    edges = await repo.find_edges(folder=folder, selected_files=selected_files, limit=2000)

    if not edges:
        return "未在选定范围内检测到任何知识图谱关联。请确认笔记中是否包含实体关系，或先执行入库扫描。"

    # 1. 内存构建无向图
    graph = nx.Graph()
    for e in edges:
        graph.add_edge(
            e["source_node"],
            e["target_node"],
            relation=e["relation"],
            file=e["from_file"],
        )

    num_nodes = graph.number_of_nodes()
    num_edges = graph.number_of_edges()

    # 2. 度中心度 → 识别 Top 7 核心枢纽概念
    centrality = nx.degree_centrality(graph)
    sorted_nodes = sorted(centrality.items(), key=lambda item: item[1], reverse=True)
    top_core_concepts = [f"**{node}** (连接度: {graph.degree(node)})" for node, _ in sorted_nodes[:7]]

    # 3. 连通分量 → 识别孤岛节点（跳过最大主连通块，筛出 <=4 个节点的小分支）
    components = sorted(nx.connected_components(graph), key=len, reverse=True)
    isolated_subgraphs = [" - ".join(sorted(comp)) for comp in components[1:] if len(comp) <= 4]

    # 4. 抽取典型关系链切片（最多 15 条，采用 Obsidian 双链语法）
    key_relations = [
        f"- [[{u}]] --({data.get('relation', '关联')})--> [[{v}]] (来源: {data.get('file')})"
        for u, v, data in list(graph.edges(data=True))[:15]
    ]

    isolated_block = (
        "\n".join(f"  * [孤岛节点]: {iso}" for iso in isolated_subgraphs[:5])
        if isolated_subgraphs
        else "  * 当前网络连通良好，无明显孤立概念"
    )

    return (
        "\n### 📊 本地知识库图谱拓扑简报\n"
        f"- **统计范围**: 实体数量: {num_nodes} 个, 关联维度: {num_edges} 条, 连通网络分支数: {len(components)} 个\n"
        f"- **核心枢纽概念 (Top Core)**: {', '.join(top_core_concepts) if top_core_concepts else '无'}\n"
        f"- **知识游离/孤岛群 (待整合)**:\n"
        f"{isolated_block}\n\n"
        "### 🔗 典型知识关系链切片:\n"
        f"{chr(10).join(key_relations)}\n"
    )

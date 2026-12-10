"""
轻量零依赖 Okapi BM25 关键词检索与 RRF 双路融合模块（src.agent.bm25）。

【为什么自研纯 Python 轻量 BM25 而不装 jieba？】
1. 零内存与零 C 盘膨胀：jieba 启动加载词典需常驻 ~50MB 内存，且默认往 C 盘 Temp 写 jieba.cache；
   本模块使用「代码驼峰/下划线拆分 + 中文单字与相邻双字（Bigram）」策略，0MB 词典内存、0 磁盘缓存；
2. 更懂程序员笔记：像 `RetrieverQueryEngine`、`Ctrl+Shift+J`、`OWASP` 这类类名与缩写，
   通用中文分词器容易切坏，而本分词器同时索引完整标识符与驼峰子词，搜全称或局部类名均能精准命中；
3. 算法 100% 透明：直接呈现工业界标准 Okapi BM25 公式与 Reciprocal Rank Fusion (RRF) 倒排秩融合公式。
"""
import math
import re
from collections import Counter
from typing import Any

# 匹配连续的英文/数字/下划线标识符，或连续的中文字符串
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_CAMEL_PART_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)|\d+")
_CJK_SPAN_RE = re.compile(r"[\u4e00-\u9fff]+")


def tokenize_tech_text(text: str) -> list[str]:
    """
    针对中英代码混合技术笔记设计的轻量分词器：
    - 英文/代码：保留完整小写词（如 `retrieverqueryengine`），并额外拆出驼峰与下划线子词（`retriever`, `query`, `engine`）；
    - 中文：同时产出单字与相邻双字 Bigram（如 `"向量检索"` -> `向, 量, 检, 索, 向量, 量检, 检索`），
      高频虚字（的/是/在）会被下方 BM25 的 IDF 自动压低权重，而双字专业术语会获得高 IDF 加成。
    """
    if not text:
        return []

    tokens: list[str] = []

    # 1. 处理英文、数字与代码标识符
    for match in _ASCII_TOKEN_RE.finditer(text):
        raw = match.group(0)
        lowered = raw.lower()
        tokens.append(lowered)

        # 按下划线与驼峰进一步拆出子词（仅当确实包含多段时追加，避免重复膨胀）
        sub_parts: list[str] = []
        for seg in raw.split("_"):
            if seg:
                sub_parts.extend(p.lower() for p in _CAMEL_PART_RE.findall(seg))
        if len(sub_parts) > 1:
            tokens.extend(sub_parts)

    # 2. 处理中文单字 + 相邻双字 Bigram
    for match in _CJK_SPAN_RE.finditer(text):
        span = match.group(0)
        tokens.extend(list(span))
        if len(span) >= 2:
            tokens.extend(span[i : i + 2] for i in range(len(span) - 1))

    return tokens


def bm25_search_parents(
    query: str,
    parent_docs: list[dict[str, Any]],
    *,
    top_k: int = 10,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[dict[str, Any]]:
    """
    在候选父块集合上执行标准 Okapi BM25 关键词相关性排序：
        IDF(t) = ln( (N - df(t) + 0.5) / (df(t) + 0.5) + 1 )
        Score(D, Q) = sum_{t in Q} IDF(t) * ( tf * (k1 + 1) ) / ( tf + k1 * (1 - b + b * |D| / avgdl) )

    小技巧：把 `source_file`（笔记路径/文件名）也拼入索引文本，搜文件名或标题快捷键时命中极准。
    """
    if not parent_docs or not query.strip():
        return []

    query_terms = tokenize_tech_text(query)
    if not query_terms:
        return []
    unique_q_terms = list(dict.fromkeys(query_terms))

    n_docs = len(parent_docs)
    doc_term_freqs: list[Counter[str]] = []
    doc_lengths: list[int] = []
    doc_freq: Counter[str] = Counter()

    for doc in parent_docs:
        combined = f"{doc.get('source_file', '')}\n{doc.get('full_context', '')}"
        terms = tokenize_tech_text(combined)
        tf = Counter(terms)
        doc_term_freqs.append(tf)
        doc_lengths.append(len(terms))
        for t in unique_q_terms:
            if t in tf:
                doc_freq[t] += 1

    avgdl = (sum(doc_lengths) / n_docs) if n_docs > 0 else 1.0
    if avgdl <= 0:
        avgdl = 1.0

    # 预计算查询词的 IDF
    idf_map: dict[str, float] = {}
    for t in unique_q_terms:
        df = doc_freq[t]
        idf_map[t] = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)

    scored_indices: list[tuple[float, int]] = []
    for idx, tf in enumerate(doc_term_freqs):
        dl = doc_lengths[idx]
        norm_denom = k1 * (1.0 - b + b * (dl / avgdl))
        score = 0.0
        for t in unique_q_terms:
            freq = tf.get(t, 0)
            if freq > 0:
                score += idf_map[t] * (freq * (k1 + 1.0)) / (freq + norm_denom)
        if score > 0.0:
            scored_indices.append((score, idx))

    scored_indices.sort(key=lambda item: item[0], reverse=True)
    return [parent_docs[idx] for _, idx in scored_indices[:top_k]]


def reciprocal_rank_fusion(
    ranked_lists: list[list[dict[str, Any]]],
    *,
    rrf_k: int = 60,
    top_k: int = 10,
) -> list[dict[str, Any]]:
    """
    标准 RRF（Reciprocal Rank Fusion，倒排秩融合）算法：
        RRF_Score(d) = sum_{list_i} 1 / (rrf_k + rank_i(d))   (rank 从 1 开始)

    作用：将「语义向量召回路」与「BM25 关键词召回路」合并去重，不受两路原始分数量纲差异影响。
    """
    rrf_scores: dict[str, float] = {}
    doc_lookup: dict[str, dict[str, Any]] = {}
    first_seen_order: dict[str, int] = {}
    order_counter = 0

    for doc_list in ranked_lists:
        for rank, doc in enumerate(doc_list, start=1):
            pid = doc.get("parent_id")
            if not pid:
                continue
            if pid not in doc_lookup:
                doc_lookup[pid] = doc
                first_seen_order[pid] = order_counter
                order_counter += 1
            rrf_scores[pid] = rrf_scores.get(pid, 0.0) + (1.0 / (rrf_k + rank))

    sorted_pids = sorted(
        rrf_scores.keys(),
        key=lambda pid: (-rrf_scores[pid], first_seen_order[pid]),
    )
    return [doc_lookup[pid] for pid in sorted_pids[:top_k]]

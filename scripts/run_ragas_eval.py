"""
CogniDuo 轻量透明版 RAGAS 一键评测运行器（scripts/run_ragas_eval.py）。

【功能说明】：
读取 `tests/evals/golden_dataset.json` 中的测试题，调用与线上完全一致的「Parent-Child 两级父子检索」，
逐题评估并汇总以下核心指标：
- Hit Rate@K        : 目标来源笔记命中率（硬指标）
- MRR               : 目标笔记平均倒数排名（硬指标）
- Context Precision : 检索结果有用性与排序精确率（RAGAS 核心：测「准不准」）
- Context Recall    : 标准答案知识点覆盖召回率（RAGAS 核心：测「全不全」）
- Faithfulness      : （加 --with-generation 时开启）AI 回答忠实度（RAGAS 核心：测「有没有幻觉」）

评测结束后自动在 `logs/ragas_eval_report.md` 生成带每题失分诊断的 Markdown 体检报告！

【用法】：
    # 1. 仅评测检索质量（推荐日常调参使用，极快且省额度）
    python scripts/run_ragas_eval.py --top-k 5

    # 2. 同时评测检索 + 学习模型生成回答的防幻觉忠实度
    python scripts/run_ragas_eval.py --top-k 5 --with-generation
"""
import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402

from src.agent.prompts import LEARNING_SYSTEM_PROMPT  # noqa: E402
from src.agent.retriever import retrieve_ranked_parents  # noqa: E402
from src.agent.workflow import get_learning_llm  # noqa: E402
from src.core.config import get_settings  # noqa: E402
from src.core.database import db_manager  # noqa: E402
from src.repositories.document_repo import DocumentRepository  # noqa: E402
from src.repositories.file_repo import FileRepository  # noqa: E402
from tests.evals.metrics import (  # noqa: E402
    EvalSampleResult,
    compute_hit_rate,
    compute_mrr,
    judge_context_precision,
    judge_context_recall,
    judge_faithfulness,
)

DEFAULT_DATASET = PROJECT_ROOT / "tests" / "evals" / "golden_dataset.json"


async def retrieve_structured_contexts(
    query: str,
    *,
    top_k_children: int,
    target_folder: str | None,
    doc_repo: DocumentRepository,
    file_repo: FileRepository,
) -> tuple[list[str], list[str]]:
    """
    直接复用线上同源的 retrieve_ranked_parents（含两级父子检索 + Qwen3-Reranker-8B 重排序），
    返回 (精排后的父块文本列表, 对应的来源文件路径列表)。
    """
    ranked_parents = await retrieve_ranked_parents(
        query,
        target_folder=target_folder,
        top_k_children=top_k_children,
        doc_repo=doc_repo,
        file_repo=file_repo,
    )
    contexts = [f"【来源笔记: {doc['source_file']}】\n{doc['full_context']}" for doc in ranked_parents]
    files = [doc["source_file"] for doc in ranked_parents]
    return contexts, files


def _render_markdown_report(
    results: list[EvalSampleResult],
    *,
    top_k: int,
    with_generation: bool,
    elapsed_sec: float,
) -> str:
    """把所有题目的评测得分与失分原因渲染为可读性极强的 Markdown 体检报告。"""
    n = len(results)
    avg_hit = sum(r.hit_rate for r in results) / n
    avg_mrr = sum(r.mrr for r in results) / n
    avg_prec = sum(r.context_precision for r in results) / n
    avg_rec = sum(r.context_recall for r in results) / n
    faith_vals = [r.faithfulness for r in results if r.faithfulness is not None]
    avg_faith = (sum(faith_vals) / len(faith_vals)) if faith_vals else None

    settings = get_settings()
    lines = [
        "# 📊 CogniDuo RAGAS 检索质量体检报告",
        "",
        f"- **评测时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **评测题数**: {n} 题 | **Top-K 子块**: `{top_k}` | **总耗时**: `{elapsed_sec:.1f}s`",
        f"- **Embedding 模型**: `{settings.EMBEDDING_MODEL}` | **裁判模型**: `{settings.ROUTER_MODEL}`",
        "",
        "## 一、全局核心指标总览",
        "",
        "| 指标 | 平均得分 | 衡量维度 | 诊断参考标准 |",
        "| :--- | :---: | :--- | :--- |",
        f"| **Hit Rate@{top_k}** | **{avg_hit:.1%}** | 期望来源笔记命中率 | `<85%` 需检查 Embedding 或切块粒度 |",
        f"| **MRR** | **{avg_mrr:.1%}** | 正确笔记排位靠前度 | `<70%` 可考虑引入 Rerank 重排序 |",
        f"| **Context Precision** | **{avg_prec:.1%}** | **检索准不准**（有用块排前、少噪音） | `<70%` 说明 `top_k` 偏大或子块语义混杂 |",
        f"| **Context Recall** | **{avg_rec:.1%}** | **检索全不全**（知识点无遗漏） | `<75%` 说明 `top_k` 偏小或父块切得太碎 |",
    ]
    if with_generation and avg_faith is not None:
        lines.append(
            f"| **Faithfulness** | **{avg_faith:.1%}** | **生成忠实度**（不超纲瞎编） | `<85%` 需收紧导师系统提示词约束 |"
        )

    lines.extend(["", "## 二、逐题明细与失分诊断", ""])
    for idx, r in enumerate(results, start=1):
        faith_str = f" | Faithfulness: `{r.faithfulness:.0%}`" if r.faithfulness is not None else ""
        lines.append(f"### {idx}. {r.question}")
        lines.append(
            f"- **得分**: Hit=`{r.hit_rate:.0%}` | MRR=`{r.mrr:.2f}` | "
            f"**Precision=`{r.context_precision:.0%}`** | **Recall=`{r.context_recall:.0%}`**{faith_str}"
        )
        lines.append(f"- **期望笔记**: `{', '.join(r.expected_files) or '-'}`")
        lines.append(f"- **实际召回**: `{', '.join(dict.fromkeys(r.retrieved_files)) or '(未召回任何片段)'}`")

        if r.missing_statements:
            lines.append("- ⚠️ **漏检的知识点（导致 Recall 扣分）**:")
            for ms in r.missing_statements:
                lines.append(f"  - {ms}")
        if r.noisy_chunks:
            lines.append("- 🧹 **混入的无关噪音片段（若排在前面会导致 Precision 扣分）**:")
            for nc in r.noisy_chunks:
                lines.append(f"  - {nc}")
        if r.hallucinated_statements:
            lines.append("- 🚨 **疑似超出笔记依据的断言（导致 Faithfulness 扣分）**:")
            for hs in r.hallucinated_statements:
                lines.append(f"  - {hs}")
        lines.append("")

    return "\n".join(lines)


async def run_evaluation(dataset_path: Path, top_k: int, with_generation: bool, output_path: Path) -> None:
    if not dataset_path.exists():
        print(f"❌ 找不到评测集文件: {dataset_path}")
        print("👉 请先运行 `python scripts/generate_eval_dataset.py` 生成黄金测试集！")
        return

    samples = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not samples:
        print("❌ 评测集为空。")
        return

    doc_repo = DocumentRepository(manager=db_manager)
    file_repo = FileRepository(manager=db_manager)
    results: list[EvalSampleResult] = []
    start_ts = time.perf_counter()

    print(f"🚀 开始运行 CogniDuo RAGAS 评测（共 {len(samples)} 题, top_k={top_k}, generation={with_generation}）...\n")

    try:
        for idx, item in enumerate(samples, start=1):
            question = item["question"]
            ground_truth = item.get("ground_truth", "")
            expected_files = item.get("expected_files", [])
            target_folder = item.get("target_folder")

            contexts, retrieved_files = await retrieve_structured_contexts(
                question,
                top_k_children=top_k,
                target_folder=target_folder,
                doc_repo=doc_repo,
                file_repo=file_repo,
            )

            hit = compute_hit_rate(retrieved_files, expected_files)
            mrr = compute_mrr(retrieved_files, expected_files)

            # 并行执行 Precision 和 Recall 裁判打分，缩短评测等待时间
            (prec, noisy), (rec, missing) = await asyncio.gather(
                judge_context_precision(question, ground_truth, contexts),
                judge_context_recall(ground_truth, contexts),
            )

            faith_score: float | None = None
            hallucinated: list[str] = []
            if with_generation:
                joined_ctx = "\n\n---\n\n".join(contexts) if contexts else "未匹配到特定本地切片"
                ans_msg = await get_learning_llm().ainvoke(
                    [
                        SystemMessage(content=f"{LEARNING_SYSTEM_PROMPT}\n\n【本地笔记参考】:\n{joined_ctx}"),
                        HumanMessage(content=question),
                    ]
                )
                faith_score, hallucinated = await judge_faithfulness(str(ans_msg.content), contexts)

            sample_res = EvalSampleResult(
                question=question,
                expected_files=expected_files,
                retrieved_files=retrieved_files,
                hit_rate=hit,
                mrr=mrr,
                context_precision=prec,
                context_recall=rec,
                faithfulness=faith_score,
                noisy_chunks=noisy,
                missing_statements=missing,
                hallucinated_statements=hallucinated,
            )
            results.append(sample_res)
            print(
                f"  [{idx:02d}/{len(samples):02d}] Hit={hit:.0%} | MRR={mrr:.2f} | "
                f"Precision={prec:.0%} | Recall={rec:.0%}  <- {question[:36]}..."
            )

        elapsed = time.perf_counter() - start_ts
        report_md = _render_markdown_report(
            results,
            top_k=top_k,
            with_generation=with_generation,
            elapsed_sec=elapsed,
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report_md, encoding="utf-8")

        n = len(results)
        print("\n" + "=" * 68)
        print(f"🏆 RAGAS 评测汇总 ({n} 题, 耗时 {elapsed:.1f}s):")
        print(f"   • Hit Rate@{top_k}     : {sum(r.hit_rate for r in results) / n:.1%}")
        print(f"   • MRR               : {sum(r.mrr for r in results) / n:.1%}")
        print(f"   • Context Precision : {sum(r.context_precision for r in results) / n:.1%}  (检索准不准)")
        print(f"   • Context Recall    : {sum(r.context_recall for r in results) / n:.1%}  (检索全不全)")
        if with_generation:
            f_vals = [r.faithfulness for r in results if r.faithfulness is not None]
            if f_vals:
                print(f"   • Faithfulness      : {sum(f_vals) / len(f_vals):.1%}  (生成防幻觉)")
        print("=" * 68)
        print(f"📄 详细逐题失分诊断报告已生成: {output_path}")
    finally:
        await db_manager.close()


def main() -> None:
    settings = get_settings()
    default_report = settings.log_path / "ragas_eval_report.md"

    parser = argparse.ArgumentParser(description="运行 CogniDuo 轻量透明版 RAGAS 检索与生成质量评测")
    parser.add_argument("--dataset", type=str, default=str(DEFAULT_DATASET), help="评测集 JSON 路径")
    parser.add_argument(
        "--top-k",
        type=int,
        default=settings.RETRIEVE_CANDIDATE_CHILDREN,
        help=f"第一阶段 Qdrant 粗召回的子块数量（默认 {settings.RETRIEVE_CANDIDATE_CHILDREN}）",
    )
    parser.add_argument("--with-generation", action="store_true", help="是否同时调用学习模型评测 Faithfulness")
    parser.add_argument("--output", type=str, default=str(default_report), help="Markdown 诊断报告输出路径")
    args = parser.parse_args()

    asyncio.run(
        run_evaluation(
            dataset_path=Path(args.dataset),
            top_k=args.top_k,
            with_generation=args.with_generation,
            output_path=Path(args.output),
        )
    )


if __name__ == "__main__":
    main()

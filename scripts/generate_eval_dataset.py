"""
黄金测试集（Golden Dataset）半自动生成脚本（scripts/generate_eval_dataset.py）。

【为什么要建 Golden Dataset？】
做 RAG 评测就像考试，必须先有一份有标准答案的「考卷」。
本脚本从你已入库的 MongoDB `document_parents` 中跨不同笔记均匀抽样内容充实的章节，
让大模型（deepseek-flash）反向出题，生成「贴近真实学习场景的问题 + 含多知识点的标准答案 + 期望命中文件」，
输出到 `tests/evals/golden_dataset.json`。

生成后你可以直接打开该 JSON 文件手动微调或追加你自己平时最常问的问题！
（注：该 JSON 已被加入 .gitignore，不会把你的私人笔记内容上传到 GitHub。）

【用法】：
    python scripts/generate_eval_dataset.py --count 8
"""
import argparse
import asyncio
import json
import random
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from src.core.database import db_manager  # noqa: E402
from src.core.retry import retry_async  # noqa: E402
from tests.evals.metrics import get_judge_llm  # noqa: E402

DEFAULT_OUTPUT = PROJECT_ROOT / "tests" / "evals" / "golden_dataset.json"

QA_GEN_SYSTEM_PROMPT = """你是一位资深的软件工程与 AI 课程出题专家。
请阅读给定的【笔记章节原文】，设计 1 道高质量的检索评测题：
1. question：模拟真实学习者在复习或排查问题时的提问（不要照抄标题原话，换一种自然的提问表述，测试语义检索能力）；
2. ground_truth：严格依据原文给出完整、准确的标准参考答案（包含 2~4 个明确的核心事实点，供后续测试召回率 Context Recall）。"""


class GeneratedQAPair(BaseModel):
    """结构化出题输出。"""

    question: str = Field(description="贴近真实学习场景的自然提问")
    ground_truth: str = Field(description="严格基于原文、包含 2~4 个关键事实点的标准参考答案")


async def generate_dataset(count: int, output_path: Path, seed: int = 42) -> None:
    """从现有知识库父块中跨文件抽样并生成黄金评测集。"""
    try:
        parents = await db_manager.document_parents.find({}).to_list(length=3000)
        # 过滤掉过短的碎片章节，保证出题质量
        rich_parents = [p for p in parents if len((p.get("full_context") or "").strip()) >= 250]
        if not rich_parents:
            print("⚠️ 未找到足够长度的已同步笔记父块，请先运行 `python scan_vault.py` 入库笔记。")
            return

        # 按来源文件分组轮询抽样，尽量覆盖不同的笔记文件而不是集中在同一篇
        by_file: dict[str, list[dict]] = {}
        for p in rich_parents:
            by_file.setdefault(p["source_file"], []).append(p)

        rng = random.Random(seed)
        for group in by_file.values():
            rng.shuffle(group)

        file_keys = sorted(by_file.keys())
        rng.shuffle(file_keys)

        selected_parents: list[dict] = []
        round_idx = 0
        while len(selected_parents) < min(count, len(rich_parents)):
            added_in_round = False
            for fk in file_keys:
                if round_idx < len(by_file[fk]):
                    selected_parents.append(by_file[fk][round_idx])
                    added_in_round = True
                    if len(selected_parents) >= count:
                        break
            if not added_in_round:
                break
            round_idx += 1

        print(f"📚 已从 {len(by_file)} 篇笔记中抽样 {len(selected_parents)} 个章节，正在生成评测问答对...")
        generator = get_judge_llm().with_structured_output(GeneratedQAPair, method="function_calling")

        dataset: list[dict] = []
        for idx, parent in enumerate(selected_parents, start=1):
            source_file = parent["source_file"]
            snippet = parent["full_context"][:2200]
            qa: GeneratedQAPair = await retry_async(
                lambda s=snippet, sf=source_file: generator.ainvoke(
                    [
                        SystemMessage(content=QA_GEN_SYSTEM_PROMPT),
                        HumanMessage(content=f"【笔记章节原文】（来源: {sf}）：\n{s}"),
                    ]
                )
            )
            dataset.append(
                {
                    "id": f"q{idx:02d}",
                    "question": qa.question.strip(),
                    "ground_truth": qa.ground_truth.strip(),
                    "expected_files": [source_file],
                    "target_folder": None,
                }
            )
            print(f"  [{idx}/{len(selected_parents)}] ✅ ({source_file}) {qa.question[:42]}...")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n🎉 黄金评测集已保存至: {output_path}（共 {len(dataset)} 题）")
        print("👉 你可以直接编辑该 JSON 微调题目，或运行 `python scripts/run_ragas_eval.py` 开始评测！")
    finally:
        await db_manager.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="从现有 Obsidian 知识库半自动生成 RAGAS 黄金测试集")
    parser.add_argument("--count", type=int, default=8, help="生成题目数量（默认 8 题）")
    parser.add_argument("--output", type=str, default=str(DEFAULT_OUTPUT), help="输出 JSON 路径")
    args = parser.parse_args()
    asyncio.run(generate_dataset(count=args.count, output_path=Path(args.output)))


if __name__ == "__main__":
    main()

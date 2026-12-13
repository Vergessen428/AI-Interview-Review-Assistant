"""Generate a blinded comparison using only the two published synthetic growth interviews."""
import argparse
import json
import random
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))

from core.interview_review import generate_interview_review
from core.model_provider import build_model, load_dotenv


def material(case_id):
    root = APP / "web" / "cases"
    case = next(c for c in json.loads((root / "catalog.json").read_text(encoding="utf-8")) if c["id"] == case_id)
    return {**case, "transcript": (root / (case_id + ".txt")).read_text(encoding="utf-8")}


def run(destination):
    if destination.exists():
        raise FileExistsError(destination)
    load_dotenv(str(APP / ".env"))
    model = build_model()
    current = material("a-growth-r2")
    older = material("a-growth-r1")
    # Both arms contain an actual candidate quote from the same earlier interview.
    # The source question is included to distinguish what the person was asked.
    old_lines = older["transcript"].splitlines()
    current["transcript"] = current["transcript"].split("\n\n")[0]
    conditions = [("无历史", None), ("与分母有关", 5), ("同项目的排期问题", 13)]
    random.SystemRandom().shuffle(conditions)
    evidence = [current["transcript"], old_lines[4] + "\n" + old_lines[5], old_lines[12] + "\n" + old_lines[13]]
    pages = ["# 同一场面试的三份复盘", "当场和历史材料均为合成问答。先读三份匿名输出，再打开 KEY.md 核对每份使用了哪段历史。",
             "## 供评阅者核对的原始材料"]
    for label, excerpt in zip(("本场", "上场片段一", "上场片段二"), evidence):
        pages += [label, "```text\n" + excerpt + "\n```"]
    key = ["# 本次回放条件", "当前题目、JD 与模型配置完全相同。三次分别执行单场复盘生成函数，预先指定送入的历史片段，独立生成。此回放检验生成阶段对历史的使用，检索路径由接口回归单独验收。"]
    for label, (name, index) in zip("ABC", conditions):
        history = []
        if index is not None:
            question = old_lines[index - 1].split("：", 1)[1]
            quote = old_lines[index].split("：", 1)[1]
            history.append({**{k: older[k] for k in ("company", "role", "round_name", "date")},
                            "gap_title": question, "evidence": quote})
        report = generate_interview_review(model, current, candidate_memory={
            "reviewed_interviews": len(history), "related_history": history})
        provenance = report["scored_by"]
        key += [f"- {label} · {name} · {provenance['provider']} / {provenance['model']} · 提示词 {provenance['prompt_version']} · {provenance['scored_at']}"]
        pages += ["## 输出 " + label, report["summary"]]
        for q in report["questions"]:
            pages += ["**" + q["question"] + "**", q.get("assessment") or "题评尚待核实",
                      "本题引文 · " + ((q.get("evidence_source") or {}).get("quote") or "未核实"),
                      "下次练习 · " + (q.get("next_practice") or "未给出")]
        for gap in report["gaps"]:
            pages += ["补强建议 · " + gap["title"], gap.get("improvement") or ""]
        for action in report["action_plan"]:
            pages += ["训练行动 · " + action["action"], action.get("reason") or ""]
    pages += ["## 人工评阅", "逐份记录：哪句原话支持它指出的首要缺口？哪项建议能让候选人立即改答？是否把旧回答的错误算在本场，或者把无关经历说成反复问题？可以判平。"]
    destination.mkdir(parents=True, exist_ok=False)
    for filename, paragraphs in (("README.md", pages), ("KEY.md", key)):
        (destination / filename).write_text("\n\n".join(filter(None, paragraphs)) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path, help="New directory for anonymous reports and their separate answer key")
    run(parser.parse_args().output_directory)

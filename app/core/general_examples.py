"""Read only the two published teaching examples. No model call or synthetic training history."""
import re

from .interview_review import _jd_requirements, _normalise_review
from .practice_cases import CASE_DIR
from .question_evidence import transcript_turns


def _require(condition):
    if not condition:
        raise ValueError("通用练习与示例复盘不一致，请核对原稿。")


def _entries(section, answers):
    """Keep the public Markdown as the single source of annotations and citations."""
    for part in section.split("### ")[1:]:
        heading, citation, *notes = part.strip().split("\n\n")
        match = re.fullmatch(r"第 (\d+) 行「(.+)」", citation)
        _require(match and match[2] in answers.get(int(match[1]), ""))
        yield heading, {"source_line": int(match[1]), "evidence": match[2]}, notes


def _observation(section, answers, field):
    (title, source, (detail,)), = _entries(section, answers)
    return {"title": title, **source, field: detail}


def example_review(case):
    """Recheck a fixed catalog entry against its transcript, JD and per-question evidence."""
    _require(case.get("id") in ("support-r1", "success-r1"))
    try:
        document = (CASE_DIR / "reviews" / (case["id"] + ".md")).read_text(encoding="utf-8")
        return _read_example(case, document)
    except (OSError, KeyError, IndexError, ValueError) as exc:
        raise ValueError("未能核对这份通用练习的原始复盘，已停止导入。") from exc


def _read_example(case, document):
    intro, *blocks = document.split("\n## ")
    _require(intro.startswith("# " + " · ".join(case[k] for k in ("company", "team", "round_name")) +
                              "\n\n" + case["date"] + " · " + case["role"] + "\n"))
    sections = dict(block.strip().split("\n\n", 1) for block in blocks)
    transcript = case["transcript"].strip()
    _require(sections["本场逐字稿"] == "```text\n" + transcript + "\n```")
    _require(sections["岗位 JD"] == case["job_description"])
    requirements = _jd_requirements(case["job_description"])
    turns = transcript_turns(transcript)
    answers = {t["line"]: t["text"] for t in turns if t["role"] == "candidate"}
    openings = [t["text"] for t in turns if t["speaker"] == "面试官"]
    probes = [t for t in turns if t["speaker"] == "面试官追问"]
    questions = []
    for index, (opening, source, notes) in enumerate(_entries(sections["逐题复盘"], answers)):
        recap, rating, scope, practice, criterion = notes
        _require(recap.startswith("回答回顾 · "))
        label, score, feedback = rating.split(" · ")
        kind, timing, basis = scope.split(" · ")
        _require(opening == openings[index] and label == "题评" and re.fullmatch("[1-5]/5", score))
        _require(kind == "追问" and practice.startswith("换场景练习 · ") and criterion.startswith("达标标准 · "))
        questions.append({
            "question": opening, **source, "score": int(score[0]), "assessment": feedback,
            "answer_summary": recap.removeprefix("回答回顾 · "),
            "follow_up_scope": [{"line": probes[index]["line"], "basis": basis,
                                 "kind": {"原题要求": "original_requirement", "新增条件": "new_condition"}[timing]}],
            "next_practice": practice.removeprefix("换场景练习 · "),
            "practice_criterion": criterion.removeprefix("达标标准 · "),
        })
    _require(len(questions) == len(openings) == len(probes) == 2)

    coverage = []
    for index, (heading, source, (rationale,)) in enumerate(_entries(sections["岗位要求覆盖"], answers), 1):
        status, requirement = heading.split(" · ")
        key = "J%d" % index
        _require(requirements.get(key) == requirement)
        coverage.append({"requirement_id": key, **source, "rationale": rationale,
                         "status": {"已覆盖": "covered", "部分覆盖": "partial"}[status]})
    _require(len(coverage) == len(requirements))
    first = questions[0]
    raw = {
        "summary": sections["本场反馈"], "questions": questions, "jd_coverage": coverage,
        "strengths": [_observation(sections["表现亮点"], answers, "why_it_worked")],
        "gaps": [_observation(sections["需要补强"], answers, "improvement")],
        "action_plan": [{"source_question": first["question"], "evidence": first["evidence"],
                         "action": first["next_practice"], "reason": first["assessment"], "priority": "高",
                         "success_criteria": [first["practice_criterion"]],
                         "next_validation": sections["怎么知道这一步有进步"]}],
    }
    review = _normalise_review(raw, transcript, coaching_mode="general", allow_legacy_score=False,
                               jd_requirements=requirements, scored_by={
                                   "provider": "example", "model": "合成练习示例",
                                   "prompt_version": "无模型调用", "rubric_version": "question-evidence-1.0"})
    _require(len(review["questions"]) == len(questions) and all(
        (q.get("evidence_source") or {}).get("line") == original["source_line"] and q.get("first_answer_source")
        and q.get("follow_up_scope") and q.get("practice_criterion") and q.get("score")
        for q, original in zip(review["questions"], questions)))
    _require(all(item.get("evidence_source") for item in review["strengths"] + review["gaps"] + review["jd_coverage"]))
    _require(review["action_plan"][0]["coaching_check"]["status"] == "cited")
    review["review_origin"] = "general_example"
    return review

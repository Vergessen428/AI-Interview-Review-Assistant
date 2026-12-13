"""Load an exact, public practice case with its matching coaching mode.

No user paths or user-authored reports are parsed. The immutable recording and
JD have to match the catalog, and each historical judgment must still pass the
workbench's current evidence and scoring rules before it can be used.
"""
import re

from .conversion_formula import USER_OVER_VIEWS
from .interview_review import _jd_requirements, _normalise_review
from .pm_skills import PM_SKILLS, PM_SKILL_DIMENSIONS
from .practice_cases import CASE_DIR, practice_catalog, practice_question_outline
from .question_evidence import question_exchanges, transcript_turns


def _check(ok, detail):
    if not ok:
        raise ValueError("练习档案与复盘不一致，请核对" + detail)


def _match(pattern, text):
    match = re.search(pattern, text, re.M)
    _check(match, "复盘字段 " + pattern[:30])
    return match


def _blocks(text, prefix):
    return [part.strip() for part in re.split("^" + prefix, text, flags=re.M)[1:]]


def _citation(text, answers):
    line, quote = _match(r"第 (\d+) 行「(.+)」", text).groups()
    _check(quote in answers.get(int(line), ""), "候选人原文 L" + line)
    return {"source_line": int(line), "evidence": quote}


def _skills(section, answers):
    skills = []
    blocks = _blocks(section, "### ")
    _check(len(blocks) == len(PM_SKILLS), "能力数量")
    for block, skill in zip(blocks, PM_SKILLS):
        header, diagnosis, quote, table = block.split("\n\n")
        _check(header.startswith(skill["name"] + " · "), header)
        rows = table.splitlines()[2:]
        dimensions = PM_SKILL_DIMENSIONS[skill["id"]]
        _check(len(rows) == len(dimensions), header)
        observations = []
        for row, dimension in zip(rows, dimensions):
            label, score, source = row.strip("| ").split(" | ")
            _check(label == dimension["label"], label)
            entry = {"id": dimension["id"]}
            if score in ("暂无依据", "待核对"):
                entry["status"] = "missing" if score == "暂无依据" else "unverified"
            else:
                _check(re.fullmatch(r"[1-5]/5", score), label + score)
                entry.update(_citation(source, answers), score=int(score[0]), status="observed")
            observations.append(entry)
        skills.append({"skill_id": skill["id"], "diagnosis": diagnosis, "dimensions": observations,
                       **_citation(quote, answers)})
    return skills


def _questions(section, transcript, answers):
    outline = practice_question_outline(transcript)
    blocks = _blocks(section, r"### \d+\. ")
    _check(len(blocks) == len(outline) > 0, "主问题数量")
    questions = []
    exchanges = question_exchanges(transcript, outline)
    for block, original, turns in zip(blocks, outline, exchanges):
        opening = block.splitlines()[0]
        first = _citation(_match("^候选人首答 · (.+)$", block)[1], answers)
        _check(opening == original["question"] and first["source_line"] == original["answer_line"]
               and first["evidence"] == original["first_answer"], opening)
        source = _citation(_match("^评语依据 · (.+)$", block)[1], answers)
        _check(any(turn["role"] == "candidate" and turn["line"] == source["source_line"]
                   and source["evidence"] in turn["text"] for turn in turns), "评语引用不属于本题")
        score, assessment = _match(r"^模型评语 · ([1-5])/5 · (.+)$", block).groups()
        questions.append({
            "question": opening, "assessment": assessment, "score": int(score),
            "evidence": "[L%d]%s" % (source["source_line"], source["evidence"]),
            "next_practice": _match("^下次练习 · (.+)$", block)[1],
        })
    return questions


def _observations(section, kind, answers):
    items = []
    for block in _blocks(section, r"\*\*"):
        title, detail, source = block.split("\n\n")
        quote = source.removeprefix("报告引文 · ")
        _check(sum(quote in answer for answer in answers.values()) == 1, title)
        item = {"title": title.removesuffix("**"), kind: detail, "evidence": quote}
        # The text export has no machine IDs. Recover this tag only for the
        # reviewed, literal user-over-views formula, never from a similar label.
        if kind == "improvement" and USER_OVER_VIEWS.fullmatch(quote):
            item["canonical_gap_id"] = "metrics_experiment__definition"
        items.append(item)
    return items


def _practice(section, answers, questions, transcript):
    block = section.split("\n\n**", 1)[0]
    title, reason, source, *rest = block.split("\n\n")
    cited = _citation(source, answers)
    line = cited["source_line"]
    owners = [q for q, turns in zip(questions, question_exchanges(transcript, questions))
              if any(t["line"] == line and t["role"] == "candidate" for t in turns)]
    _check(len(owners) == 1, "练习来源")
    question = owners[0]
    if title.startswith("先练这道原题"):
        _check(title.endswith(question["question"]), "练习原题")
        title, reason = reason, question["assessment"]
    return {"source_question": question["question"], "evidence": cited["evidence"],
            "action": title.strip("*"), "priority": "高", "reason": reason,
            "success_criteria": [s[2:] for s in "\n".join(rest).splitlines() if s.startswith("- ")]}


def _replay_review(case, markdown):
    """Recheck historical scores with the current scoring and evidence code."""
    expected_title = "# " + " · ".join(case[key] for key in ("company", "team", "round_name"))
    _check(markdown.splitlines()[0] == expected_title, "公司、团队与轮次")
    sections = {k: v.strip() for k, v in (block.split("\n", 1) for block in _blocks(markdown, "## "))}
    text, jd = case["transcript"], case["job_description"]
    _check(sections["岗位 JD"].strip() == jd and
           sections["本场逐字稿"].split("```text\n", 1)[-1].removesuffix("```").strip() == text,
           case["id"] + " 的 JD 和逐字稿")
    date, role, model, prompt, rubric = _match(r"^(\d{4}-.+) \| (.+) \| (.+) \| 提示词 (.+) \| 量表 (.+)$",
                                              markdown).groups()
    _check((date, role) == (case["date"], case["role"]), "面试日期与岗位")
    answers = {turn["line"]: turn["text"] for turn in transcript_turns(text) if turn["role"] == "candidate"}
    questions = _questions(sections["逐题复盘"], text, answers)
    requirements = _jd_requirements(jd)
    coverage = []
    requirements_text = _blocks(sections["岗位要求覆盖"], r"\*\*")
    _check(len(requirements_text) == len(requirements), "岗位要求数量")
    for requirement_id, block in zip(requirements, requirements_text):
        header, source, rationale = block.split("\n\n")
        requirement, status = header.split("** · ")
        _check(requirement == requirements[requirement_id], requirement)
        coverage.append({"requirement": requirement, "requirement_id": requirement_id,
                         "status": {"已覆盖": "covered", "部分覆盖": "partial"}[status],
                         "skill_id": "business_context", "rationale": rationale, **_citation(source, answers)})
    raw = {
        "summary": sections["本场诊断"].strip().split("\n\n")[0],
        "scored_by": {"provider": "gemini", "model": model, "prompt_version": prompt, "rubric_version": rubric},
        "questions": questions, "skill_diagnosis": _skills(sections["六项能力"], answers),
        "jd_coverage": coverage,
        "strengths": _observations(sections["表现亮点"], "why_it_worked", answers),
        "gaps": _observations(sections["需要补强"], "improvement", answers),
        "action_plan": [_practice(sections["下次面试前练什么"], answers, questions, text)],
    }
    review = _normalise_review(raw, text, allow_legacy_score=False, jd_requirements=requirements)
    _check(len(review["questions"]) == len(questions) and
           all(q.get("evidence_source") and q.get("score") for q in review["questions"]), "题内引用")
    _check(all(item.get("evidence_source") for item in review["strengths"] + review["gaps"]), "优点和缺口原话")
    _check(len(coverage) == len(requirements) and all(j.get("evidence_source") for j in review["jd_coverage"]), "JD 依据")
    total, percent = _match(r"训练分 \*\*(\d+)/100\*\*，加权证据覆盖 \*\*(\d+)%", markdown).groups()
    _check(review["score_summary"]["coach_score"] == int(total) and
           round(review["review_quality"]["evidence_coverage"] * 100) == int(percent), case["id"] + " 的评分")
    for q, block in zip(review["questions"], _blocks(sections["逐题复盘"], r"### \d+\. ")):
        supplement = re.search(r"本题单独补评 · (.+) · 提示词 (.+)", block)
        if supplement:
            q["assessment_scored_by"] = {**review["scored_by"], "model": supplement[1],
                                         "prompt_version": supplement[2], "stage": "question_citation_review"}
    review["review_origin"] = "practice_replay"
    return review


def published_review(record):
    key = record.get("practice_case_id")
    case = practice_catalog().get(key) if isinstance(key, str) else None
    fields = ("company", "role", "round_name", "date", "transcript", "job_description")
    if (not case or any(case[name] != record.get(name) for name in fields)
            or any(record.get(k) for k in ("resume_id", "resume_context", "personal_notes", "note_rehearsal", "research_context", "jd_analysis"))):
        raise ValueError("材料与练习原稿不一致，不能套用示例复盘。请按当前材料保存并重新复盘。")
    general = case.get("coaching_mode") == "general"
    if record.get("coaching_mode", "auto") not in ("auto", "general" if general else "pm"):
        raise ValueError("复盘方式与示例不一致。请按当前材料保存并重新复盘。")
    if general:
        from .general_examples import example_review
        return example_review(case)
    try:
        source = (CASE_DIR / "reviews" / (case["id"] + ".md")).read_text(encoding="utf-8")
        return _replay_review(case, source)
    except (OSError, KeyError, IndexError, ValueError) as exc:
        raise ValueError("未能核对这份练习的原始复盘，已停止导入。") from exc

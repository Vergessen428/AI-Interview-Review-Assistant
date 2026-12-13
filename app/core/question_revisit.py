"""A user-selected question, its own edits and later interview evidence."""
from datetime import date

from .demo_interview import distinct_interviews, is_builtin_demo
from .practice_cases import case_source_fields
from .question_evidence import question_text


def _questions(record):
    return [q for q in (record.get("review") or {}).get("questions") or [] if isinstance(q, dict)]


def _day(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _round(record, groups):
    fields = {key: record.get(key) or "" for key in ("id", "company", "role", "round_name", "date")}
    team = groups[record["application_id"]].get("team", "")
    fields["application_team"] = team
    fields["practice"] = is_builtin_demo(record) or bool(case_source_fields(record, team))
    return fields


def revisit_snapshot(records, groups):
    selected = next((r for r in records if r.get("revisit_question_id")), None)
    if selected is None:
        return None
    qid = selected["revisit_question_id"]
    question = next((q for q in _questions(selected) if q.get("question_id") == qid), {})
    view = {"interview": _round(selected, groups), "question_id": qid,
            "question": question.get("question") or selected.get("revisit_title") or "原题暂不可用",
            "note": (selected.get("revisit_notes") or {}).get(qid, ""), "first_answer": None,
            "attempt": (question.get("attempts") or [None])[-1], "later": None}
    if selected.get("review_stale") or not selected.get("transcript") or not question:
        return view
    view["first_answer"] = question.get("first_answer_source")
    start = _day(selected.get("date"))
    title = question_text(view["question"])
    if not view["first_answer"] or not start or not title:
        return view
    # A repeated title within a single interview cannot uniquely identify a later occurrence.
    later = []
    for record in distinct_interviews(records):
        day = _day(record.get("date"))
        if not day or day <= start or not record.get("transcript") or record.get("review_stale"):
            continue
        same = [q for q in _questions(record) if question_text(q.get("question")) == title]
        if (len(same) == 1 and same[0].get("first_answer_source")
                and _round(record, groups)["practice"] == view["interview"]["practice"]):
            later.append((day, record, same[0]))
    if later:
        _, record, match = max(later, key=lambda item: (item[0], item[1]["id"]))
        view["later"] = {"interview": _round(record, groups), "question_id": match["question_id"],
                          "first_answer": match["first_answer_source"]}
    return view


def update_revisit(records, payload):
    record = next((r for r in records if r.get("id") == payload.get("interview_id")), None)
    qid = payload.get("question_id")
    if not record or not isinstance(qid, str) or not qid:
        raise ValueError("请重新选择要回看的原题。")
    action = payload.get("action")
    if action == "pin":
        question = next((q for q in _questions(record) if q.get("question_id") == qid), None)
        if not question or record.get("review_stale") or not record.get("transcript") or not question.get("first_answer_source"):
            raise ValueError("请选择有本场原始首答的题目。")
        for row in records:
            row.pop("revisit_question_id", None)
            row.pop("revisit_title", None)
        record["revisit_question_id"] = qid
        record["revisit_title"] = question["question"]
    elif record.get("revisit_question_id") != qid:
        raise ValueError("首页正在回看另一题，请重新打开后再保存。")
    elif action == "unpin":
        record.pop("revisit_question_id", None)
        record.pop("revisit_title", None)
    elif action == "note":
        note = payload.get("note")
        if not isinstance(note, str) or len(note) > 1200:
            raise ValueError("回看笔记最多可写 1200 字。")
        notes = record.setdefault("revisit_notes", {})
        if payload.get("previous_note") != notes.get(qid, ""):
            raise ValueError("这道题的笔记已更新，请刷新核对后再保存。")
        if note.strip():
            notes[qid] = note.strip()
        else:
            notes.pop(qid, None)
    else:
        raise ValueError("不支持的回看操作。")

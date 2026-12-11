"""Bind a training target and later observations to two actual interview exchanges."""

from datetime import date

from .coaching_evidence import practice_view
from .demo_interview import distinct_interviews, is_builtin_demo
from .probe_scope import scope_for_answer
from .question_evidence import candidate_quote, question_exchanges, question_text
from .review_identity import has_current_review, stable_id


def interview_day(record):
    try:
        return date.fromisoformat(str(record.get("date") or ""))
    except ValueError:
        return None


def practice_material(record):
    return record.get("material_source") == "practice" or bool(record.get("practice_case_id")) or is_builtin_demo(record)


def prior_interviews(records, current):
    cutoff = interview_day(current)
    if not cutoff:
        return []
    practice = practice_material(current)
    return [row for row in records if row.get("id") != current.get("id") and practice_material(row) == practice
            and (day := interview_day(row)) is not None and day < cutoff]


def question_index(transcript, review):
    questions = [q for q in review.get("questions") or [] if isinstance(q, dict)]
    return {question_text(q["question"]): (q, turns)
            for q, turns in zip(questions, question_exchanges(transcript, questions)) if turns}


def action_target(record, action, questions):
    action = practice_view(action)
    opening = question_text(action.get("source_question"))
    if not opening or opening not in questions or not action.get("id") or not action.get("action"):
        return None
    question, turns = questions[opening]
    source = candidate_quote(action.get("evidence"), turns)
    if not source or sum(char.isalnum() for char in source["quote"]) < 4:
        return None
    target = {
        "interview_id": record["id"], "action_id": action["id"],
        "question": question["question"], "source": source, "action": action["action"],
        "success_criteria": action.get("success_criteria") or [],
        "next_validation": action.get("next_validation") or "",
    }
    # A regenerated action can keep its id for the user's practice history while
    # its exercise or criteria change. Old observations must not validate a new target.
    return {**target, "target_key": stable_id("target", target)}


def historical_action_targets(records, limit=8):
    targets = []
    for row in sorted(distinct_interviews(records), key=lambda r: str(r.get("date") or ""), reverse=True):
        if not has_current_review(row):
            continue
        questions = question_index(row.get("transcript"), row["review"])
        actions = [a for a in row["review"].get("action_plan") or [] if isinstance(a, dict)]
        for action in sorted(actions, key=lambda a: bool(a.get("is_primary")), reverse=True):
            target = action_target(row, action, questions)
            if target:
                targets.append(target)
                if len(targets) >= limit:
                    return targets
    return targets


def checked_observation(row, questions):
    if not isinstance(row, dict) or row.get("result") not in ("demonstrated", "partial"):
        return None
    opening = question_text(row.get("question"))
    reason = str(row.get("reason") or "").strip()
    if opening not in questions or not reason:
        return None
    question, turns = questions[opening]
    source = candidate_quote(row.get("evidence"), turns)
    if not source or sum(char.isalnum() for char in source["quote"]) < 4:
        return None
    if scope_for_answer(question.get("follow_up_scope"), turns, source["line"]) == "new_condition":
        return None
    return {
        "target_key": row["target_key"], "question": question["question"],
        "question_id": question.get("question_id", ""), "evidence": source["quote"],
        "source": source, "result": row["result"], "reason": reason[:500],
    }


def normalise_action_checks(rows, targets, transcript, review):
    if not isinstance(rows, list) or not targets:
        return []
    keys = {target["target_key"] for target in targets}
    questions = question_index(transcript, review)
    checks = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("target_key"), str) or row["target_key"] not in keys:
            continue
        observation = checked_observation(row, questions)
        if observation:
            key = row["target_key"]
            checks[key] = None if key in checks else observation
    return [check for check in checks.values() if check]

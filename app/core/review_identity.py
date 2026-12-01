"""Server-owned identities for new reviews and pre-ID local archives."""
import hashlib
import json
from collections import Counter

from .question_evidence import question_text


def has_current_review(record):
    return isinstance(record, dict) and isinstance(record.get("review"), dict) and not record.get("review_stale")


def stable_id(prefix, *values):
    material = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return prefix + "-" + hashlib.sha256(material.encode()).hexdigest()[:20]


def action_signature(action):
    return stable_id("action", action.get("action"), action.get("next_validation"),
                     action.get("success_criteria") or [], sorted(action.get("source_skill_ids") or []),
                     sorted(action.get("source_gap_ids") or []))


def identify_items(items, id_field, signature):
    items = [item for item in items if isinstance(item, dict)]
    ids = Counter(item.get(id_field) for item in items)
    occupied = {value for value, count in ids.items() if value and count == 1}
    for item in items:
        original = item.get(id_field)
        if original and ids[original] == 1:
            continue
        if original:
            item.setdefault("legacy_id", original)
        base = signature(item)
        value = base
        counter = 1
        while value in occupied:
            counter += 1
            value = f"{base}-{counter}"
        item[id_field] = value
        occupied.add(value)


def identify_review(review):
    questions = review.get("questions") or []
    identify_items(questions, "question_id", lambda q: stable_id("question", question_text(q.get("question"))))
    for question in questions:
        if isinstance(question, dict):
            question.setdefault("advice_id", stable_id("advice", question["question_id"], question.get("next_practice")))
    actions = review.get("action_plan") or []
    identify_items(actions, "id", action_signature)
    for action in actions:
        if isinstance(action, dict):
            action["action_key"] = action["id"]

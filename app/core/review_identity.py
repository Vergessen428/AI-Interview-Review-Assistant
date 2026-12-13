"""Server-owned identities for new reviews and pre-ID local archives."""
import hashlib
import json
from collections import Counter

from .question_evidence import MISSING_EVIDENCE, evidence_verifier, question_exchanges, question_text, split_material, transcript_turns


def review_needs_evidence(record):
    """Recognise an explicitly empty diagnosis without downgrading older unmeasured reviews."""
    review = record.get("review")
    if not isinstance(review, dict) or record.get("review_stale"):
        return False
    quality = review.get("review_quality")
    if not isinstance(quality, dict) or quality.get("answered_questions") != 0 or quality.get("evidence_coverage") != 0:
        return False

    # Unlabelled hand-written notes can support a qualitative finding even with no skill score.
    transcript = record.get("transcript") or ""
    lines = transcript.splitlines()
    material = "\n".join(lines[turn["line"] - 1] for turn in transcript_turns(transcript)
                         if turn["role"] != "interviewer")
    verify = evidence_verifier(material)
    observations = [item for key in ("gaps", "strengths", "jd_coverage", "skill_diagnosis")
                    for item in review.get(key) or [] if isinstance(item, dict)]
    for skill in review.get("skill_diagnosis") or []:
        if isinstance(skill, dict):
            observations.extend(gap for gap in skill.get("gaps") or [] if isinstance(gap, dict))
    for item in observations:
        quote = item.get("evidence")
        if quote and quote != MISSING_EVIDENCE and (record.get("transcript_cleared") or verify(quote) != MISSING_EVIDENCE):
            return False
    for action in review.get("action_plan") or []:
        if isinstance(action, dict) and verify(action.get("evidence")) != MISSING_EVIDENCE:
            return False
    # A question matched to actual dialogue is usable even when the model omits its synopsis.
    questions = [q for q in review.get("questions") or [] if isinstance(q, dict)]
    return not any(turn["role"] == "candidate" and turn["text"].strip()
                   for exchange in question_exchanges(transcript, questions) for turn in exchange)


def has_current_review(record):
    return (isinstance(record, dict) and isinstance(record.get("review"), dict)
            and not record.get("review_stale") and split_material(record.get("transcript"))[1] is None
            and not review_needs_evidence(record))


def stable_id(prefix, *values):
    material = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return prefix + "-" + hashlib.sha256(material.encode()).hexdigest()[:20]


def action_signature(action):
    # Tags classify activities, but cannot identify the answer and exercise a user practised.
    return stable_id("action", question_text(action.get("source_question")), action.get("evidence") or "",
                     action.get("action") or "", sorted(action.get("success_criteria") or []),
                     action.get("next_validation") or "")


def advice_signature(question):
    return stable_id("advice", question["question_id"], question.get("next_practice"),
                     question.get("practice_criterion") or "")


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
            question.setdefault("advice_id", advice_signature(question))
    actions = review.get("action_plan") or []
    identify_items(actions, "id", action_signature)
    for action in actions:
        if isinstance(action, dict):
            action["action_key"] = action["id"]

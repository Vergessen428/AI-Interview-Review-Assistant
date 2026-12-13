"""Read-only explanations for the training targets used in a single review.

Snapshots contain only references. Always resolve them through the *current*
eligible archive, rather than retaining a second copy of anyone's transcript.
"""

from .action_validation import action_target, historical_action_targets, practice_material, prior_interviews, question_index
from .question_evidence import transcript_turns
from .review_identity import has_current_review


def explain_memory(records, interview_id, *, overrides_for_scope=None):
    current = next((r for r in records if r.get("id") == interview_id), None)
    if current is None:
        return None
    history = prior_interviews(records, current)
    text = current.get("transcript") or ""
    trace = (current.get("review") or {}).get("memory_retrieval")
    replay = not (has_current_review(current) and isinstance(trace, dict)
                  and isinstance(trace.get("selected"), list) and text)
    if replay:
        trace = {}
        scope = "practice" if practice_material(current) else "personal"
        overrides = overrides_for_scope(scope) if overrides_for_scope else {}
        historical_action_targets(history, transcript=text, trace=trace, gap_overrides=overrides)
    earlier = {r["id"]: r for r in history if has_current_review(r)}
    turns = transcript_turns(text)
    lines = {turn["line"]: turn for turn in turns}
    # Never attach an answer from a later question, or across unlabelled text.
    adjacent = {}
    for question, answer in zip(turns, turns[1:]):
        if question["role"] == "interviewer" and answer["role"] == "candidate":
            adjacent[question["line"]] = answer
            adjacent[answer["line"]] = question
    items = []
    for ref in trace["selected"][:8]:
        if not isinstance(ref, dict):
            continue
        record = earlier.get(ref.get("interview_id"))
        if not record or record.get("date") != ref.get("date"):
            continue
        review = record["review"]
        action = next((a for a in review.get("action_plan", [])
                       if isinstance(a, dict) and a.get("id") == ref.get("action_id")), None)
        if not action:
            continue
        index = question_index(record.get("transcript"), review)
        target = action_target(record, action, index)
        if not target or target["target_key"] != ref.get("target_key"):
            continue
        hit = lines.get(ref.get("line"))
        items.append({
            **{k: record.get(k, "") for k in ("date", "company", "role", "round_name")},
            "interview_id": record["id"], "reason": ref.get("reason"),
            "question": target["question"], "action": target["action"],
            "criteria": target["success_criteria"], "source": target["source"],
            "match": hit, "adjacent": adjacent.get(ref.get("line")),
            "sent_to_model": not replay and ref.get("sent_to_model") is True,
        })
    return {
        "mode": "preview" if replay else "review",
        "version": trace.get("version"), "candidate_count": trace.get("candidate_count"),
        "selected_count": len(trace["selected"]), "unavailable": len(trace["selected"]) - len(items),
        "items": items,
    }

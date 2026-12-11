"""Coverage required for an overall training score and comparable rubric observations."""
from .pm_skills import PM_SKILL_DIMENSIONS


def limit_sparse_score(review, *, historical=False):
    quality = review.get("review_quality") or {}
    coverage = quality.get("evidence_coverage")
    summary = review.get("score_summary")
    # Use the same coverage boundary as a medium-confidence review. Archives
    # containing only a historical total retain their explicit legacy display.
    if not isinstance(summary, dict) or not isinstance(coverage, (int, float)) or coverage >= 0.4:
        return
    if not any(isinstance(d, dict) and d.get("score") is not None
               for skill in review.get("skill_diagnosis") or [] if isinstance(skill, dict)
               for d in skill.get("dimensions") or []):
        return
    if historical and summary.get("coach_score") is not None:
        summary.setdefault("historical_coach_score", summary["coach_score"])
    summary.update(coach_score=None, score_scope="dimensions_only", training_band="分项证据有限")


def dimension_observations(skill, locate):
    """Use candidate statements with valid rubric levels, never interviewer lines or recalled notes."""
    rows = {}
    for dim in skill.get("dimensions") or []:
        if not isinstance(dim, dict) or dim.get("status") not in {"observed", "contradicted"}:
            continue
        score = dim.get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or score not in (1, 2, 3, 4, 5):
            continue
        saved = dim.get("evidence_source")
        if "evidence_source" in dim and (not isinstance(saved, dict) or saved.get("role") != "candidate"):
            continue
        citation = locate(dim.get("evidence"), (saved or {}).get("line", dim.get("source_line")))
        if citation and citation["role"] == "candidate" and (not saved or saved.get("quote") == citation["quote"]):
            rows[dim.get("id")] = {"score": int(score), "evidence": citation["quote"], "line": citation["line"]}
    return rows


def compare_dimensions(skill_id, earlier, latest):
    """Describe only changes on the overlapping part of the two scoring rubrics."""
    pairs = []
    for dim in PM_SKILL_DIMENSIONS[skill_id]:
        key = dim["id"]
        if key not in earlier or key not in latest:
            continue
        if earlier[key]["evidence"] == latest[key]["evidence"] and earlier[key]["score"] != latest[key]["score"]:
            # A changed rating of the same quotation cannot establish changed performance.
            continue
        pairs.append({"id": key, "label": dim["label"], "weight": dim["weight"],
                      "before": earlier[key], "after": latest[key]})
    return pairs

"""Deterministic, compact long-term memory for the PM interview coach.

All aggregation here is plain, reproducible Python (no model calls): recurring
weaknesses are counted by a controlled tag, skill trends compare the latest
score against the mean of earlier ones, and stage gates the cold-start guidance.
"""

import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
import re
from typing import Any, Dict, List

from .demo_interview import distinct_interviews
from .review_identity import has_current_review
from .question_evidence import transcript_turns
from .pm_skills import PM_SKILL_DIMENSIONS, derive_role_family, gap_tag_ids


# Trend: latest score vs. mean of earlier scores. A move of at least this many
# points (on the 1-5 scale) counts as improving / declining; otherwise stable.
_TREND_DELTA = 0.5
_VALIDATION_DELTA = 0.5

# Stage gates, based on how many interviews have been reviewed.
_STAGE_EMERGING_MIN = 2
_STAGE_ESTABLISHED_MIN = 5

# Outcome feedback is descriptive until enough records exist in both groups.
_OUTCOME_DESCRIPTIVE_MIN = 4
_OUTCOME_STABLE_MIN = 6
_OUTCOME_GROUP_MIN = 2


def _normalise_match_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(value or "").lower())


def _review_score(skill: Dict[str, Any]) -> float:
    for key in ("exact_score", "score"):
        try:
            value = float(skill.get(key))
        except (TypeError, ValueError):
            continue
        if 1 <= value <= 5:
            return value
    return None


def _verified_skill_evidence(skill: Dict[str, Any]) -> str:
    evidence = str(skill.get("evidence", "")).strip()
    if evidence and not evidence.startswith("（无转写原文"):
        return evidence[:500]
    for dimension in skill.get("dimensions") if isinstance(skill.get("dimensions"), list) else []:
        if not isinstance(dimension, dict):
            continue
        status = str(dimension.get("status", "")).strip()
        evidence = str(dimension.get("evidence", "")).strip()
        if status in {"observed", "contradicted"} and evidence and not evidence.startswith("（无转写原文"):
            return evidence[:500]
    return ""


def _review_gap_ids(review: Dict[str, Any]) -> set:
    ids = set()
    for gap in review.get("gaps") if isinstance(review.get("gaps"), list) else []:
        if isinstance(gap, dict):
            value = str(gap.get("canonical_gap_id", "") or gap.get("gap_id", "")).strip()
            if value:
                ids.add(value)
    for skill in review.get("skill_diagnosis") if isinstance(review.get("skill_diagnosis"), list) else []:
        if not isinstance(skill, dict):
            continue
        for gap in skill.get("gaps") if isinstance(skill.get("gaps"), list) else []:
            if isinstance(gap, dict) and str(gap.get("gap_id", "")).strip():
                ids.add(str(gap["gap_id"]).strip())
    return ids


def _compatible_interview(source: Dict[str, Any], candidate: Dict[str, Any]) -> bool:
    source_profile = source.get("jd_profile") if isinstance(source.get("jd_profile"), dict) else {}
    candidate_profile = candidate.get("jd_profile") if isinstance(candidate.get("jd_profile"), dict) else {}
    source_family = str(source_profile.get("role_family", "") or derive_role_family(source.get("role", ""), source.get("jd_analysis"))).strip()
    candidate_family = str(candidate_profile.get("role_family", "") or derive_role_family(candidate.get("role", ""), candidate.get("jd_analysis"))).strip()
    if not source_family or not candidate_family or source_family != candidate_family:
        return False
    return (
        _normalise_match_text(source.get("company"))
        and _normalise_match_text(source.get("company")) == _normalise_match_text(candidate.get("company"))
    ) or (
        _normalise_match_text(source.get("role"))
        and _normalise_match_text(source.get("role")) == _normalise_match_text(candidate.get("role"))
    )


def _validation_sources(record):
    """Index candidate quotations once per interview for cross-session training checks."""
    review = record["review"]
    turns = transcript_turns(record.get("transcript"))
    skills, gaps = {}, {}
    for skill in review.get("skill_diagnosis") or []:
        if not isinstance(skill, dict):
            continue
        items = [skill] + [d for d in skill.get("dimensions") or []
                           if isinstance(d, dict) and d.get("status") in {"observed", "contradicted"}]
        for item in items:
            quote = _gap_source(record, item, turns)["evidence"]
            if quote:
                skills[skill.get("skill_id")] = (skill, quote)
                break
    for gap in review.get("gaps") or []:
        if isinstance(gap, dict):
            quote = _gap_source(record, gap, turns)["evidence"]
            if quote:
                gaps[(gap.get("canonical_gap_id"), quote)] = gap
    return skills, gaps


def _validation_for_action(source, action, later, indices):
    gap_ids = {value for value in action.get("source_gap_ids") or [] if value and value != "other"}
    skill_ids = [key for key in action.get("source_skill_ids") or [] if key in PM_SKILL_DIMENSIONS]
    if not skill_ids:
        skill_ids = sorted({key.split("__", 1)[0] for key in gap_ids} & set(PM_SKILL_DIMENSIONS))
    base = {
        "status": "pending", "interview_id": "", "source_skill_id": "", "delta": None,
        "evidence": "", "source_evidence": "", "computed_at": "",
        "match_reason": "等待后续同岗位面试中可核对的候选人原话。",
    }
    if not skill_ids or not source.get("date"):
        base["match_reason"] = "来源面试缺日期或训练行动未关联具体能力。"
        return base
    source_skills, source_gaps = indices[id(source)]
    for candidate in later:
        skills, gaps = indices[id(candidate)]
        skill_id = next((sid for sid in skill_ids if sid in skills), None)
        if not skill_id:
            continue
        skill, quote = skills[skill_id]
        before_skill, before_quote = source_skills.get(skill_id, ({}, ""))
        before, after = _review_score(before_skill), _review_score(skill)
        identity, complete = _scoring_identity(source["review"])
        comparable = complete and identity == _scoring_identity(candidate["review"])[0]
        base.update(
            interview_id=candidate.get("id", ""), source_skill_id=skill_id, evidence=quote,
            source_evidence=before_quote, status="inconclusive",
            match_reason="可比能力分没有达到 0.5 分的提升。",
        )
        if comparable and before is not None and after is not None:
            base.update(before_score=before, after_score=after, delta=round(after - before, 1))
        else:
            base["match_reason"] = "两场的有效评分或评分口径不足以比较分数。"
        # A shared tag alone does not establish that the mistake persisted.
        for (tag, gap_quote), gap in gaps.items():
            if tag not in gap_ids:
                continue
            link = gap.get("same_issue_as")
            if not isinstance(link, dict):
                continue
            reason = str(link.get("reason") or "").strip()
            earlier = str(link.get("evidence") or "").strip()
            if (link.get("interview_id") == source.get("id") and (tag, earlier) in source_gaps
                    and reason and reason not in (tag, gap.get("title"))):
                base.update(status="recurring", evidence=gap_quote, source_evidence=earlier, match_reason=reason)
                return base
        if gap_ids & _review_gap_ids(candidate["review"]):
            base["match_reason"] = "后续复盘也有相同缺口标签，尚需核对具体原因。"
        elif base["delta"] is not None and base["delta"] >= _VALIDATION_DELTA:
            base.update(status="supported", match_reason="后续面试覆盖相应能力，两场可比训练分有所上升。")
        return base
    return base


def compute_validations(records: List[Dict[str, Any]]) -> Dict[Any, Dict[str, Any]]:
    """Compare each action with the first compatible later interview covering its skill."""
    reviewed = sorted((record for record in distinct_interviews(records) if has_current_review(record)),
                      key=lambda r: (r.get("date") or "", r.get("created_at") or "", r.get("id") or ""))
    result = {}
    if not any(r["review"].get("action_plan") for r in reviewed):
        return result
    indices = {id(record): _validation_sources(record) for record in reviewed}
    for source in reviewed:
        actions = source["review"].get("action_plan") or []
        if not actions:
            continue
        later = [r for r in reviewed if (r.get("date") or "") > (source.get("date") or "")
                 and _compatible_interview(source, r)]
        for action in actions:
            if isinstance(action, dict):
                key = (str(source.get("id") or ""), str(action.get("id") or ""))
                result[key] = _validation_for_action(source, action, later, indices)
    return result


def read_related_interviews(records: List[Dict[str, Any]], skill_id: str = "", gap_id: str = "", limit: int = 3) -> List[Dict[str, Any]]:
    """Return bounded historical evidence fragments, never raw interview text."""
    limit = max(1, min(3, int(limit or 3)))
    skill_id = str(skill_id or "").strip()
    gap_id = str(gap_id or "").strip()
    rows = []
    for interview in sorted(
        [item for item in distinct_interviews(records) if has_current_review(item)],
        key=lambda item: str(item.get("date", "")),
        reverse=True,
    ):
        review = interview.get("review") or {}
        matched = []
        turns = transcript_turns(interview.get("transcript"))
        for skill in review.get("skill_diagnosis") if isinstance(review.get("skill_diagnosis"), list) else []:
            if skill_id and isinstance(skill, dict) and skill.get("skill_id") == skill_id:
                evidence = _verified_skill_evidence(skill)
                if evidence:
                    matched.append({"gap_title": "", "evidence": evidence})
        for gap in review.get("gaps") if isinstance(review.get("gaps"), list) else []:
            if not isinstance(gap, dict):
                continue
            candidate_gap = str(gap.get("canonical_gap_id", "") or gap.get("gap_id", "")).strip()
            if gap_id and candidate_gap != gap_id:
                continue
            evidence = _gap_source(interview, gap, turns)["evidence"]
            if evidence:
                matched.append({"gap_title": str(gap.get("title", ""))[:180], "evidence": evidence[:500]})
        for match in matched:
            rows.append({
                "company": str(interview.get("company", ""))[:120],
                "role": str(interview.get("role", ""))[:120],
                "round_name": str(interview.get("round_name", ""))[:80],
                "date": str(interview.get("date", ""))[:20],
                "gap_title": match["gap_title"],
                "skill_id": skill_id,
                "evidence": match["evidence"],
            })
            if len(rows) >= limit:
                return rows
    return rows


def _skill_trend(scores: List[float]) -> str:
    """improving / stable / declining from a date-ordered score series."""
    if len(scores) < 2:
        return "insufficient_data"
    latest = scores[-1]
    earlier = scores[:-1]
    diff = latest - (sum(earlier) / len(earlier))
    if diff >= _TREND_DELTA:
        return "improving"
    if diff <= -_TREND_DELTA:
        return "declining"
    return "stable"


def _stage_for(reviewed_count: int) -> Dict[str, Any]:
    if reviewed_count < _STAGE_EMERGING_MIN:
        return {"stage": "cold_start", "interviews_to_unlock_trend": _STAGE_EMERGING_MIN - reviewed_count}
    if reviewed_count < _STAGE_ESTABLISHED_MIN:
        return {"stage": "emerging", "interviews_to_unlock_trend": 0}
    return {"stage": "established", "interviews_to_unlock_trend": 0}


def _scoring_identity(review: Dict[str, Any]):
    scored_by = review.get("scored_by") if isinstance(review.get("scored_by"), dict) else {}
    provider = str(scored_by.get("provider", "")).strip() or "legacy_unknown"
    model = str(scored_by.get("model", "")).strip() or "legacy_unknown"
    prompt_version = str(scored_by.get("prompt_version", "")).strip() or "legacy_unknown"
    rubric_version = str(scored_by.get("rubric_version", "")).strip() or "legacy_unknown"
    complete = "legacy_unknown" not in {provider, model, prompt_version, rubric_version}
    return (provider, model, prompt_version, rubric_version), complete


def _outcome_signal(reviewed: List[Dict[str, Any]], comparable: str) -> Dict[str, Any]:
    groups = {"passed": [], "failed": []}
    for interview in reviewed:
        outcome = str(interview.get("outcome", "")).strip().lower()
        if outcome not in groups:
            continue
        # Legacy records without an explicit source remain readable, but must
        # not enter outcome feedback: only a declared self-report is eligible.
        outcome_source = str(interview.get("outcome_source", "")).strip().lower()
        if outcome_source != "self_reported":
            continue
        review = interview.get("review") or {}
        summary = review.get("score_summary") or {}
        try:
            score = float(summary.get("coach_score"))
        except (TypeError, ValueError):
            score = None
        # A zero coach score means that no scoreable skill was observed. Do not
        # turn an evidence-empty review into a meaningful outcome datapoint.
        if score is None or score <= 0:
            scores = []
            for skill in review.get("skill_diagnosis") or []:
                try:
                    skill_score = float(skill.get("exact_score"))
                except (TypeError, ValueError):
                    try:
                        skill_score = float(skill.get("score"))
                    except (TypeError, ValueError):
                        continue
                if 1 <= skill_score <= 5:
                    scores.append(skill_score)
            if not scores:
                continue
            score = sum(scores) / len(scores) * 20
        if 0 <= score <= 100:
            groups[outcome].append(score)

    total = len(groups["passed"]) + len(groups["failed"])
    result = {
        "status": "insufficient_data",
        "sample_count": total,
        "minimum_descriptive_sample": _OUTCOME_DESCRIPTIVE_MIN,
        "minimum_stable_sample": _OUTCOME_STABLE_MIN,
        "group_minimum": _OUTCOME_GROUP_MIN,
        "passed": {"count": len(groups["passed"]), "average_coach_score": None},
        "failed": {"count": len(groups["failed"]), "average_coach_score": None},
        "direction": "unknown",
        "interpretation": "至少需要 4 场有明确结果的面试，才展示描述性反馈；这不是录用预测。",
        "comparability": comparable,
    }
    for name, scores in groups.items():
        if scores:
            result[name]["average_coach_score"] = round(sum(scores) / len(scores), 1)
    if total < _OUTCOME_DESCRIPTIVE_MIN:
        return result
    passed_average = result["passed"]["average_coach_score"]
    failed_average = result["failed"]["average_coach_score"]
    if passed_average is not None and failed_average is not None:
        delta = passed_average - failed_average
        result["direction"] = "passed_higher" if delta >= 5 else "failed_higher" if delta <= -5 else "no_clear_difference"
    result["status"] = "descriptive"
    result["interpretation"] = "这是带样本数的描述性分组观察，不表示分数导致了面试结果。"
    if total >= _OUTCOME_STABLE_MIN and all(len(groups[name]) >= _OUTCOME_GROUP_MIN for name in groups):
        result["status"] = "ready" if comparable == "comparable" else "mixed_scoring"
        if comparable != "comparable":
            result["interpretation"] = "样本达到门槛，但评分模型或版本不完全一致，只能谨慎参考。"
    return result


def _gap_source(interview, gap, turns):
    quote = str(gap.get("evidence") or "").strip()
    source = {key: str(interview.get(key) or "") for key in ("company", "role", "round_name", "date")}
    source.update(interview_id=str(interview.get("id") or ""), evidence="", evidence_status="unverified")
    if not quote or quote.startswith("（无转写原文"):
        return source
    # Keep legacy excerpts readable even after their transcript is cleared.
    source["unverified_excerpt"] = quote
    if len(quote) < 4:
        return source
    lines = str(interview.get("transcript") or "").splitlines()
    matches = [turn for turn in turns if quote in lines[turn["line"] - 1]]
    if len(matches) != 1 or matches[0]["role"] != "candidate":
        return source
    line = matches[0]["line"]
    if lines[line - 1].count(quote) != 1:
        return source
    source.pop("unverified_excerpt")
    source.update(evidence=quote, evidence_status="verified", speaker="candidate", line=line)
    return source


def _summarise_gap(group):
    sources = group["sources"]
    verified = {
        (s["interview_id"], s["evidence"]): s for s in sources
        if s["evidence_status"] == "verified" and s["interview_id"]
    }
    interview_ids = {s["interview_id"] for s in sources if s["interview_id"]}
    verified_ids = {iid for iid, _ in verified}
    group.update(interview_count=len(interview_ids), occurrences=len(sources), verified_occurrences=len(verified))
    group["status"] = "single" if len(interview_ids) == 1 and verified else "insufficient_evidence"
    if len(verified_ids) >= 2:
        group["status"] = "compare"

    # Each semantic comparison was made during review. Recheck both ends against
    # surviving records, then count only the quotes linked to that specific reason.
    by_reason = {}
    for current, link in group.pop("_links"):
        reason = str(link.get("reason") or "").strip()
        if not reason or reason in {group["title"], group["canonical_gap_id"]}:
            continue
        previous = verified.get((str(link.get("interview_id") or ""), str(link.get("evidence") or "")))
        if not previous or current["evidence_status"] != "verified" or previous["interview_id"] == current["interview_id"]:
            continue
        matched = by_reason.setdefault(reason, {})
        for source in (previous, current):
            matched[source["source_number"]] = source
    comparisons = [
        {"reason": reason, "sources": [matched[n] for n in sorted(matched)]}
        for reason, matched in by_reason.items()
    ]
    group["comparisons"] = comparisons
    if comparisons:
        most_supported = max(comparisons, key=lambda c: len({s["interview_id"] for s in c["sources"]}))
        group.update(status="recurring", repeated_sources=most_supported["sources"], repeat_reason=most_supported["reason"])
    return group


def report_source_version(interviews, gap_overrides):
    """Identify report inputs independently of snapshot times and question practice drafts."""
    digest = hashlib.sha256()
    for record in distinct_interviews(interviews):
        if not has_current_review(record):
            continue
        review = record["review"]
        fields = {key: record.get(key) for key in (
            "id", "date", "created_at", "company", "role", "round_name", "outcome", "outcome_source", "transcript",
        )}
        fields["review"] = {key: review.get(key) for key in (
            "summary", "schema_version", "scored_by", "score_summary", "gaps", "skill_diagnosis", "action_plan",
        )}
        fields["questions"] = [
            {key: value for key, value in question.items() if key != "attempts"}
            for question in review.get("questions") or [] if isinstance(question, dict)
        ]
        digest.update(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode())
    digest.update(json.dumps(gap_overrides, ensure_ascii=False, sort_keys=True).encode())
    return digest.hexdigest()


def training_priority(action):
    """Prefer higher declared priority, unresolved evidence, primary actions, and recent sources."""
    validation = action.get("validation") or {}
    return (
        {"高": 3, "中": 2, "低": 1}.get(action.get("priority"), 0),
        validation.get("status") != "supported",
        bool(action.get("repeat_reason")) or validation.get("status") == "recurring",
        bool(action.get("is_primary")),
        str(action.get("source_date") or ""),
    )


def build_candidate_memory(interviews: List[Dict[str, Any]], gap_overrides: Dict[str, Dict[str, Any]] = None) -> Dict[str, Any]:
    gap_overrides = gap_overrides if isinstance(gap_overrides, dict) else {}
    stored_count = len(interviews)
    interviews = distinct_interviews(interviews)
    reviewed = [item for item in interviews if has_current_review(item)]
    # Sort by date ascending so "latest" and trend are deterministic. A missing
    # date is treated as earliest, so undated records never masquerade as recent.
    reviewed_sorted = sorted(reviewed, key=lambda item: str(item.get("date", "") or ""))

    validations = compute_validations(reviewed)
    interview_labels = {
        str(record.get("id") or ""): " · ".join(filter(None, (record.get("date"), record.get("company"), record.get("round_name"))))
        for record in reviewed
    }

    skill_scores: Dict[str, List[float]] = defaultdict(list)
    skill_sources: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    gap_groups: Dict[str, Dict[str, Any]] = {}
    open_actions: List[Dict[str, Any]] = []
    validation_rows: List[Dict[str, Any]] = []
    timeline: List[Dict[str, str]] = []
    scoring_identities = set()
    has_unknown_scoring = False

    for interview in reviewed_sorted:
        review = interview.get("review") or {}
        timeline.append({
            "id": str(interview.get("id", "")),
            "company": str(interview.get("company", "")),
            "role": str(interview.get("role", "")),
            "round_name": str(interview.get("round_name", "")),
            "date": str(interview.get("date", "")),
            "outcome": str(interview.get("outcome", "")),
            "updated_at": str(interview.get("updated_at", "")),
            "review_schema_version": str(review.get("schema_version", "legacy_unknown")),
        })
        identity, complete = _scoring_identity(review)
        scoring_identities.add(identity)
        has_unknown_scoring = has_unknown_scoring or not complete
        turns = transcript_turns(str(interview.get("transcript") or ""))
        for gap in review.get("gaps") or []:
            if not isinstance(gap, dict):
                continue
            title = str(gap.get("title", "")).strip()
            raw_canonical = str(gap.get("canonical_gap_id", "")).strip()
            canonical = raw_canonical if raw_canonical in gap_tag_ids() else ""
            # Count by the controlled tag when present; fall back to the title for
            # old data (no tag) or the heterogeneous "other" bucket.
            if canonical and canonical != "other":
                key, out_canonical = canonical, canonical
            elif title:
                key, out_canonical = "title::" + title, "other"
            else:
                continue
            override = gap_overrides.get(key) if isinstance(gap_overrides.get(key), dict) else {}
            if override.get("ignored") is True:
                continue
            display_title = str(override.get("title", "")).strip()[:160] or title
            group = gap_groups.setdefault(key, {"gap_key": key, "canonical_gap_id": out_canonical, "title": display_title, "sources": [], "_links": []})
            if display_title:
                group["title"] = display_title
            source = _gap_source(interview, gap, turns)
            existing = next((s for s in group["sources"] if (
                s["interview_id"] == source["interview_id"]
                and s["evidence"] == source["evidence"]
                and s.get("unverified_excerpt") == source.get("unverified_excerpt")
            )), None)
            if existing is None:
                source["source_number"] = len(group["sources"]) + 1
                group["sources"].append(source)
            else:
                source = existing
            if isinstance(gap.get("same_issue_as"), dict):
                group["_links"].append((source, gap["same_issue_as"]))
        for skill in review.get("skill_diagnosis") or []:
            skill_id = str(skill.get("skill_id", "")).strip()
            if skill_id not in PM_SKILL_DIMENSIONS:
                continue
            try:
                exact_score = float(skill.get("exact_score"))
            except (TypeError, ValueError):
                exact_score = None
            if exact_score is None:
                try:
                    exact_score = float(skill.get("score"))
                except (TypeError, ValueError):
                    exact_score = None
            if skill_id and exact_score is not None and 1 <= exact_score <= 5:
                skill_scores[skill_id].append(exact_score)
                skill_sources[skill_id].append({
                    "interview_id": str(interview.get("id", "")),
                    "company": str(interview.get("company", "")),
                    "role": str(interview.get("role", "")),
                    "round_name": str(interview.get("round_name", "")),
                    "date": str(interview.get("date", "")),
                    "score": int(round(exact_score)) if exact_score.is_integer() else round(exact_score, 1),
                    "exact_score": round(exact_score, 1),
                    "evidence": str(skill.get("evidence", ""))[:500],
                })
        for action in review.get("action_plan") or []:
            if not isinstance(action, dict):
                continue
            key = (str(interview.get("id") or ""), str(action.get("id") or ""))
            validation = validations[key]
            target = interview_labels.get(validation["interview_id"], "")
            validation_rows.append({
                **validation,
                "action_id": key[1], "source_interview_id": key[0],
                "source_date": interview.get("date") or "",
                "source_label": interview_labels.get(key[0], ""), "target_label": target,
                "action": str(action.get("action") or "")[:500],
            })
            if not action.get("done"):
                criteria = action.get("success_criteria") if isinstance(action.get("success_criteria"), list) else []
                open_actions.append({
                    "action_id": str(action.get("id", ""))[:100],
                    "source_gap_ids": list(action.get("source_gap_ids") or []),
                    "action": str(action.get("action", ""))[:500],
                    "reason": str(action.get("reason", ""))[:700],
                    "priority": str(action.get("priority", "中"))[:10],
                    "success_criteria": [str(value)[:300] for value in criteria if str(value).strip()][:4],
                    "next_validation": str(action.get("next_validation", ""))[:500],
                    "acceptance_status": str(action.get("acceptance_status", "pending"))[:20],
                    "acceptance_note": str(action.get("acceptance_note", ""))[:800],
                    "source_interview_id": str(action.get("source_interview_id", interview.get("id", "")))[:80],
                    "source_date": str(action.get("source_interview_date", interview.get("date", "")))[:20],
                    "from": "%s · %s" % (interview.get("company", ""), interview.get("round_name", "面试")),
                    "validation": validation_rows[-1],
                    "is_primary": bool(action.get("is_primary")),
                })

    skill_summary = []
    for skill_id, scores in skill_scores.items():
        skill_summary.append({
            "skill_id": skill_id,
            "average_score": round(sum(scores) / len(scores), 1),
            "observations": len(scores),
            "latest_score": scores[-1],
            "trend": _skill_trend(scores),
            "trend_comparable": False,
            "sources": skill_sources[skill_id][-8:],
        })
    skill_summary.sort(key=lambda item: (item["average_score"], -item["observations"]))

    recurring_gaps = sorted(
        (_summarise_gap(group) for group in gap_groups.values()),
        key=lambda group: (group["status"] != "recurring", -group["interview_count"], -group["occurrences"], group["title"]),
    )[:8]

    validation_summary = {"supported": 0, "recurring": 0, "inconclusive": 0, "pending": 0}
    for row in validation_rows:
        validation_summary[row["status"]] = validation_summary.get(row["status"], 0) + 1
    recent_validations = sorted(
        validation_rows,
        key=lambda item: (item["target_label"] or item["source_date"], item["source_date"]),
        reverse=True,
    )[:6]

    if not scoring_identities:
        comparability = "no_data"
    elif has_unknown_scoring:
        comparability = "legacy_unknown"
    elif len(scoring_identities) > 1:
        comparability = "mixed_model"
    else:
        comparability = "comparable"
    for item in skill_summary:
        item["trend_comparable"] = comparability == "comparable"

    memory = {
        "memory_version": "1.4",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "report_version": report_source_version(interviews, gap_overrides),
        "reviewed_interviews": len(reviewed),
        "stale_review_count": sum(1 for item in interviews if item.get("review_stale")),
        "total_interviews": len(interviews),
        "demo_duplicate_count": stored_count - len(interviews),
        "recurring_gaps": recurring_gaps,
        "skill_summary": skill_summary,
        "open_action_count": len(open_actions),
        "open_actions": sorted(open_actions, key=training_priority, reverse=True),
        "validation_summary": validation_summary,
        "recent_validations": recent_validations,
        "timeline": sorted(timeline, key=lambda item: item.get("date", "")),
        "scoring_providers": sorted({identity[0] for identity in scoring_identities}),
        "scoring_models": sorted({identity[1] for identity in scoring_identities}),
        "gap_overrides": [value for value in gap_overrides.values() if isinstance(value, dict)],
        "mixed_scoring": comparability in {"mixed_model", "legacy_unknown"},
        "comparability": comparability,
    }
    replay_inputs = []
    for interview in reviewed_sorted:
        review = interview.get("review") or {}
        scored_by = review.get("scored_by") if isinstance(review.get("scored_by"), dict) else {}
        replay_inputs.append({
            "interview_id": str(interview.get("id", "")),
            "date": str(interview.get("date", "")),
            "updated_at": str(interview.get("updated_at", "")),
            "review_schema_version": str(review.get("schema_version", "legacy_unknown")),
            "scored_by": {
                "provider": str(scored_by.get("provider", "legacy_unknown"))[:80] or "legacy_unknown",
                "model": str(scored_by.get("model", "legacy_unknown"))[:160] or "legacy_unknown",
                "prompt_version": str(scored_by.get("prompt_version", "legacy_unknown"))[:40] or "legacy_unknown",
                "rubric_version": str(scored_by.get("rubric_version", "legacy_unknown"))[:40] or "legacy_unknown",
            },
        })
    memory["audit"] = {
        "aggregation": "deterministic",
        "algorithm_version": "growth-memory-1.4.2",
        "replayable": True,
        "input_count": len(replay_inputs),
        "inputs": replay_inputs,
        "override_keys": sorted(str(key)[:180] for key in gap_overrides.keys()),
        "notes": [
            "长期记忆由结构化复盘和用户治理修改重新计算，不由模型直接生成。",
            "能力趋势只能在评分身份可比时作为趋势展示。",
        ],
    }
    memory["outcome_signal"] = _outcome_signal(reviewed_sorted, comparability)
    memory.update(_stage_for(len(reviewed)))
    return memory

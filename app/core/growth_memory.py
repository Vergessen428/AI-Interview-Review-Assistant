"""Deterministic, compact long-term memory for the interview coach.

All aggregation here is plain, reproducible Python (no model calls): recurring
weaknesses are counted by a controlled tag, score comparisons use shared
rubric dimensions, and stage gates the cold-start guidance.
"""

import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List

from .action_validation import (action_target, checked_observation, ignored_action, interview_day,
                                practice_material, question_index, validate_action_evidence)
from .coaching_evidence import practice_view
from .conversion_formula import USER_OVER_VIEWS, conversion_event, formula_observation
from .round_changes import interview_changes
from .demo_interview import distinct_interviews
from .growth_comparison import is_only_measurement_limit
from .review_identity import has_current_review, review_needs_evidence
from .question_evidence import first_answer_source, performance_quote_locator, question_text, transcript_turns
from .pm_skills import PM_SKILLS, PM_SKILL_DIMENSIONS, gap_tag_ids
from .score_evidence import compare_dimensions, dimension_observations


_ALGORITHM_VERSION = "growth-memory-1.9.0"

# Minimum difference on the shared rubric dimensions of the last two observations.
_TREND_DELTA = 0.5

# Stage gates, based on how many interviews have been reviewed.
_STAGE_EMERGING_MIN = 2
_STAGE_ESTABLISHED_MIN = 5

# Outcome feedback is descriptive until enough records exist in both groups.
_OUTCOME_DESCRIPTIVE_MIN = 4
_OUTCOME_STABLE_MIN = 6
_OUTCOME_GROUP_MIN = 2


def _gap_key(gap):
    """Use the same identity for label controls, related history and report inputs."""
    tag = str(gap.get("canonical_gap_id", "")).strip()
    if tag != "other" and tag in gap_tag_ids():
        return tag
    title = str(gap.get("title", "")).strip()
    return "title::" + title if title else ""


def ignored_gap(gap, gap_overrides):
    override = (gap_overrides or {}).get(_gap_key(gap))
    return isinstance(override, dict) and override.get("ignored") is True


def _validation_sources(record, gap_overrides=None):
    review = record["review"]
    turns = transcript_turns(record.get("transcript"))
    gaps = {}
    for gap in review.get("gaps") or []:
        if isinstance(gap, dict) and not ignored_gap(gap, gap_overrides):
            ref = _gap_source(record, gap, turns)
            tag = gap.get("canonical_gap_id") or gap.get("gap_id")
            if tag and ref["evidence"]:
                gaps[(tag, ref["evidence"])] = (gap, ref)
    questions = question_index(record.get("transcript"), review)
    checks = {}
    for row in review.get("action_checks") or []:
        if not isinstance(row, dict) or not isinstance(row.get("target_key"), str):
            continue
        ref = row.get("source") or {}
        citation = "[L%s] %s" % (ref.get("line"), row.get("evidence")) if isinstance(ref, dict) else ""
        checked = checked_observation({**row, "evidence": citation}, questions)
        if checked:
            key = checked["target_key"]
            checks[key] = None if key in checks else checked
    return questions, gaps, checks


def _validation_for_action(source, action, later, indices):
    base = {
        "status": "pending", "interview_id": "", "source_skill_id": "", "delta": None,
        "evidence": "", "source_evidence": "", "computed_at": "",
        "match_reason": "尚未找到可核对这项具体训练的后续问答。",
    }
    source_questions, source_gaps, _ = indices[id(source)]
    target = action_target(source, action, source_questions)
    opening = question_text(action.get("source_question"))
    if opening:
        _, source_turns = source_questions.get(opening, ({}, []))
        allowed_lines = {t["line"] for t in source_turns if t["role"] == "candidate"}
        source_gaps = {key: value for key, value in source_gaps.items() if value[1]["line"] in allowed_lines}
    gap_ids = set(practice_view(action).get("source_gap_ids") or []) - {"other"}
    fallback = base
    for candidate in later:  # newest first; keep looking past unrelated topics and tag-only hints
        questions, gaps, checks = indices[id(candidate)]
        match = checks.get(target["target_key"]) if target else None
        if match:
            turns = questions[question_text(match["question"])][1]
            match = validate_action_evidence(target, match, turns)
        if match:
            ref = match["source"]
            in_opening = ref["stage"] == "first_answer"
            met = match["result"] == "demonstrated"
            label = "首答中完成：" if in_opening and met else ("首答只完成一部分：" if in_opening else "追问后补答：")
            return {**base, "status": "supported" if in_opening and met else "inconclusive",
                    "interview_id": candidate["id"], "evidence": ref["quote"], "source_evidence": target["source"]["quote"],
                    "stage": ref["stage"], "question_id": match["question_id"], "question": match["question"],
                    "line": ref["line"], "source_line": target["source"]["line"], "match_reason": label + match["reason"]}
        for (tag, quote), (gap, ref) in gaps.items():
            if tag not in gap_ids:
                continue
            link = gap.get("same_issue_as")
            before = source_gaps.get((tag, str((link or {}).get("evidence") or "").strip())) if isinstance(link, dict) else None
            reason = str(link.get("reason") or "").strip() if isinstance(link, dict) else ""
            if before and link.get("interview_id") == source.get("id") and reason and reason not in (tag, gap.get("title")):
                earlier = before[1]
                if ((target and earlier["line"] != target["source"]["line"]) or is_only_measurement_limit(quote)
                        or is_only_measurement_limit(earlier["evidence"])):
                    continue
                return {**base, "status": "recurring", "interview_id": candidate["id"], "evidence": quote,
                        "source_evidence": earlier["evidence"], "line": ref["line"], "source_line": earlier["line"],
                        "match_reason": reason}
            if fallback is base and any(key[0] == tag for key in source_gaps):
                fallback = {**base, "status": "inconclusive", "interview_id": candidate["id"], "evidence": quote,
                            "line": ref["line"], "match_reason": "两场都有这个缺口标签，具体原因仍需核对。"}
        if fallback is base and target and question_text(target["question"]) in questions:
            question, exchange = questions[question_text(target["question"])]
            first = first_answer_source(exchange)
            if first:
                fallback = {**base, "status": "inconclusive", "interview_id": candidate["id"],
                            "line": first["line"], "source_line": target["source"]["line"],
                            "evidence": first["quote"], "source_evidence": target["source"]["quote"],
                            "question_id": question.get("question_id", ""), "question": question["question"],
                            "match_reason": "再次问到同一道题，尚无已核实的目标行为判断。"}
    return fallback


def compute_validations(records: List[Dict[str, Any]], indices=None) -> Dict[Any, Dict[str, Any]]:
    """Rebuild action evidence from later rounds with a specific comparable opportunity."""
    reviewed = sorted((r for r in distinct_interviews(records) if has_current_review(r)),
                      key=lambda r: (str(r.get("date") or ""), str(r.get("id") or "")), reverse=True)
    result = {}
    if not any(r["review"].get("action_plan") for r in reviewed):
        return result
    if indices is None:
        indices = {id(record): _validation_sources(record) for record in reviewed}
    dates = {id(record): interview_day(record) for record in reviewed}
    practice = {id(record): practice_material(record) for record in reviewed}
    for source in reviewed:
        actions = source["review"].get("action_plan") or []
        if not actions:
            continue
        day = dates[id(source)]
        later = [r for r in reviewed if r.get("id") != source.get("id") and practice[id(r)] == practice[id(source)]
                 and day and dates[id(r)] and day < dates[id(r)]]
        for action in actions:
            if isinstance(action, dict):
                key = (str(source.get("id") or ""), str(action.get("id") or ""))
                result[key] = _validation_for_action(source, action, later, indices)
    return result


def read_related_interviews(records: List[Dict[str, Any]], skill_id: str = "", gap_id: str = "", limit: int = 3,
                            *, gap_overrides=None) -> List[Dict[str, Any]]:
    """Return one verified quotation per distinct interview on the requested subject."""
    limit = max(1, min(3, int(limit or 3)))
    rows = []
    for interview in sorted(distinct_interviews(records), key=lambda row: str(row.get("date") or ""), reverse=True):
        if not has_current_review(interview) or not interview.get("id"):
            continue
        review = interview["review"]
        turns = transcript_turns(interview.get("transcript"))
        items = []
        for gap in review.get("gaps") or []:
            if not isinstance(gap, dict) or ignored_gap(gap, gap_overrides):
                continue
            tag = gap.get("canonical_gap_id") or gap.get("gap_id") or ""
            if gap_id and tag == gap_id and (not skill_id or tag.split("__")[0] == skill_id):
                items.append((gap, str(gap.get("title") or ""), tag))
        if skill_id and not gap_id:
            for skill in review.get("skill_diagnosis") or []:
                if not isinstance(skill, dict) or skill.get("skill_id") != skill_id:
                    continue
                items.append((skill, "", ""))
                items.extend((d, "", "") for d in skill.get("dimensions") or []
                             if isinstance(d, dict) and d.get("status") in ("observed", "contradicted"))
        for item, title, tag in items:
            ref = _gap_source(interview, item, turns)
            if ref["evidence"]:
                rows.append({**ref, "gap_title": title[:180], "gap_id": tag, "skill_id": skill_id,
                             "evidence": ref["evidence"][:500]})
                break
        if len(rows) >= limit:
            break
    return rows


def _skill_trend(pairs):
    if not pairs:
        return "insufficient_data"
    diff = sum((p["after"]["score"] - p["before"]["score"]) * p["weight"] for p in pairs) / sum(p["weight"] for p in pairs)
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
        if review.get("coaching_mode") == "general" or summary.get("score_scope") == "dimensions_only":
            continue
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
    if len(matches) != 1:
        return source
    line = matches[0]["line"]
    if lines[line - 1].count(quote) != 1:
        return source
    if matches[0]["role"] == "unknown" and all(t["role"] == "unknown" for t in turns):
        source.update(evidence_status="located_note", speaker="note", line=line)
        return source
    if matches[0]["role"] != "candidate":
        return source
    source.pop("unverified_excerpt")
    source.update(evidence=quote, evidence_status="verified", speaker="candidate", line=line)
    return source


def _complete_conversion_sources(group, reviewed):
    if not group:
        return
    verified_lines = {(s["interview_id"], s.get("line")): s for s in group["sources"] if s["evidence_status"] == "verified"}
    if not any(USER_OVER_VIEWS.fullmatch(re.sub(r"\s+", "", s["evidence"])) for s in verified_lines.values()):
        return
    by_question = defaultdict(list)
    for row in reviewed:
        for opening, (question, exchange) in question_index(row.get("transcript"), row["review"]).items():
            event = conversion_event(opening)
            if not event or not question.get("question_id"):
                continue
            # Use the same whole exchange as the dated change and the exercise.
            # A correction in the supplement must not be promoted to another
            # unresolved instance just because the first line matched.
            observation = formula_observation(event, exchange)
            if observation and observation[0] == "recurring":
                turn = observation[1]
                existing = verified_lines.get((row.get("id"), turn["line"]))
                by_question[(practice_material(row), opening)].append((row, question, turn, existing))
    for (_, opening), matches in by_question.items():
        # An earlier review must already have identified a definition gap on this
        # exact formula line. A shared question label alone cannot create a gap.
        anchor = next((ref for _, _, _, ref in matches if ref and
                       USER_OVER_VIEWS.fullmatch(re.sub(r"\s+", "", ref["evidence"]))), None)
        if not anchor or len({row["id"] for row, _, _, _ in matches}) < 2:
            continue
        for row, question, turn, ref in matches:
            if ref is None:
                ref = {k: str(row.get(k) or "") for k in ("company", "role", "round_name", "date")}
                ref.update(interview_id=row["id"], line=turn["line"], evidence=turn["text"], speaker="candidate",
                           evidence_status="verified", source_number=len(group["sources"]) + 1)
                group["sources"].append(ref)
            ref.update(question_id=question["question_id"], stage="first_answer")
            if ref["interview_id"] != anchor["interview_id"]:
                event = conversion_event(opening)
                reason = f"回答{event}转化率时，首答用{event}人数除以页面访问或浏览次数。同一用户重复访问会被多次计入分母。"
                group["_links"].append((ref, {"interview_id": anchor["interview_id"], "evidence": anchor["evidence"],
                                               "reason": reason, "confirmation_source": "checked_formula"}))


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
    formula_reasons = set()
    for current, link in group.pop("_links"):
        reason = str(link.get("reason") or "").strip()
        if not reason or reason in {group["title"], group["canonical_gap_id"]}:
            continue
        previous = verified.get((str(link.get("interview_id") or ""), str(link.get("evidence") or "")))
        if not previous or current["evidence_status"] != "verified" or previous["interview_id"] == current["interview_id"]:
            continue
        if any(is_only_measurement_limit(s["evidence"]) for s in (previous, current)):
            continue
        if link.get("confirmation_source") == "checked_formula":
            formula_reasons.add(reason)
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
        if most_supported["reason"] in formula_reasons:
            group["confirmation_source"] = "checked_formula"
    return group


def report_source_version(interviews, gap_overrides):
    """Identify report inputs independently of snapshot times and question practice drafts."""
    digest = hashlib.sha256(_ALGORITHM_VERSION.encode())
    for record in distinct_interviews(interviews):
        if not has_current_review(record):
            continue
        review = record["review"]
        fields = {key: record.get(key) for key in (
            "id", "application_id", "date", "created_at", "company", "role", "round_name", "outcome", "outcome_source", "transcript",
        )}
        fields["review"] = {key: review.get(key) for key in (
            "summary", "schema_version", "coaching_mode", "scored_by", "score_summary", "gaps", "skill_diagnosis", "action_plan", "action_checks",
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
        (action.get("coaching_check") or {}).get("status") != "unverified",
        {"高": 3, "中": 2, "低": 1}.get(action.get("priority"), 0),
        validation.get("status") != "supported",
        bool(action.get("repeat_reason")) or validation.get("status") == "recurring",
        bool(action.get("is_primary")),
        str(action.get("source_date") or ""),
    )


def growth_population(interviews, scope=None):
    """Keep personal history and practice cases as distinct comparison populations."""
    if scope not in (None, "personal", "practice"):
        raise ValueError("请选择个人面试或练习案例。")
    groups = {"personal": [], "practice": []}
    for row in interviews:
        groups["practice" if practice_material(row) else "personal"].append(row)
    selected = scope or ("practice" if groups["practice"] and not groups["personal"] else "personal")
    counts = {key: len(distinct_interviews(rows)) for key, rows in groups.items()}
    return selected, groups[selected], counts


def build_candidate_memory(interviews: List[Dict[str, Any]], gap_overrides: Dict[str, Dict[str, Any]] = None, *, scope=None) -> Dict[str, Any]:
    gap_overrides = gap_overrides if isinstance(gap_overrides, dict) else {}
    scope, interviews, counts = growth_population(interviews, scope)
    stored_count = len(interviews)
    interviews = distinct_interviews(interviews)
    reviewed = [item for item in interviews if has_current_review(item)]
    # Sort by date ascending so "latest" and trend are deterministic. A missing
    # date is treated as earliest, so undated records never masquerade as recent.
    reviewed_sorted = sorted(reviewed, key=lambda item: str(item.get("date", "") or ""))

    indices = {id(record): _validation_sources(record, gap_overrides) for record in reviewed}
    validations = compute_validations(reviewed, indices)
    interview_labels = {
        str(record.get("id") or ""): " · ".join(filter(None, (record.get("date"), record.get("company"), record.get("round_name"))))
        for record in reviewed
    }

    skill_scores: Dict[str, List[float]] = defaultdict(list)
    skill_sources: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    observations = defaultdict(list)
    gap_groups: Dict[str, Dict[str, Any]] = {}
    open_actions: List[Dict[str, Any]] = []
    validation_rows: List[Dict[str, Any]] = []
    timeline: List[Dict[str, str]] = []
    scoring_identities = set()
    coaching_modes = {"general": 0, "pm": 0}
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
        # Legacy reviews were generated with the PM framework. A general interview
        # contributes evidence and actions, never an observation on that rubric.
        general = review.get("coaching_mode") == "general"
        coaching_modes["general" if general else "pm"] += 1
        identity, complete = _scoring_identity(review)
        if not general:
            scoring_identities.add(identity)
            has_unknown_scoring = has_unknown_scoring or not complete
        turns = transcript_turns(str(interview.get("transcript") or ""))
        locate = performance_quote_locator(interview.get("transcript"))
        for gap in review.get("gaps") or []:
            if not isinstance(gap, dict):
                continue
            title = str(gap.get("title", "")).strip()
            key = _gap_key(gap)
            if not key:
                continue
            out_canonical = "other" if key.startswith("title::") else key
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
        for skill in (() if general else review.get("skill_diagnosis") or []):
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
                observations[skill_id].append((identity if complete else None, dimension_observations(skill, locate)))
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
            if not isinstance(action, dict) or ignored_action(action, gap_overrides):
                continue
            key = (str(interview.get("id") or ""), str(action.get("id") or ""))
            validation = validations[key]
            target_key = (action_target(interview, action, indices[id(interview)][0]) or {}).get("target_key", "")
            action = practice_view(action)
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
                    "target_key": target_key,
                    "source_question": str(action.get("source_question") or "")[:600],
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
                    "coaching_check": action.get("coaching_check") or {},
                    "is_primary": bool(action.get("is_primary")),
                })

    skill_summary = []
    skill_names = {s["id"]: s["name"] for s in PM_SKILLS}
    for skill_id, scores in skill_scores.items():
        sources = skill_sources[skill_id]
        pairs = []
        if len(sources) >= 2:
            before, after = sources[-2:]
            (old_version, old_dims), (new_version, new_dims) = observations[skill_id][-2:]
            old_day, new_day = interview_day(before), interview_day(after)
            if (old_day and new_day and old_day < new_day and before["interview_id"] != after["interview_id"]
                    and old_version and old_version == new_version):
                pairs = compare_dimensions(skill_id, old_dims, new_dims)
        skill_summary.append({
            "skill_id": skill_id,
            "skill_name": skill_names[skill_id],
            "average_score": round(sum(scores) / len(scores), 1),
            "observations": len(scores),
            "latest_score": scores[-1],
            "trend": _skill_trend(pairs),
            "trend_comparable": bool(pairs),
            "compared_dimensions": pairs,
            "sources": skill_sources[skill_id][-8:],
        })
    skill_summary.sort(key=lambda item: (item["average_score"], -item["observations"]))

    _complete_conversion_sources(gap_groups.get("metrics_experiment__definition"), reviewed_sorted)
    changes = interview_changes(reviewed_sorted, indices, gap_groups, gap_overrides)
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
    memory = {
        "memory_version": "1.4",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "report_version": report_source_version(interviews, gap_overrides),
        "reviewed_interviews": len(reviewed),
        "coaching_modes": coaching_modes,
        "scope": scope,
        "scope_counts": counts,
        "stale_review_count": sum(1 for item in interviews if item.get("review_stale")),
        "insufficient_evidence_review_count": sum(review_needs_evidence(item) for item in interviews),
        "total_interviews": len(interviews),
        "demo_duplicate_count": stored_count - len(interviews),
        "recurring_gaps": recurring_gaps,
        "interview_changes": changes,
        "skill_summary": skill_summary,
        "open_action_count": len(open_actions),
        "open_actions": sorted(open_actions, key=training_priority, reverse=True),
        "validation_summary": validation_summary,
        "recent_validations": recent_validations,
        "timeline": sorted(timeline, key=lambda item: item.get("date", "")),
        "scoring_providers": sorted({identity[0] for identity in scoring_identities}),
        "scoring_models": sorted({identity[1] for identity in scoring_identities}),
        "gap_overrides": [{**value, "gap_key": key} for key, value in gap_overrides.items() if isinstance(value, dict)],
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
        "algorithm_version": _ALGORITHM_VERSION,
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

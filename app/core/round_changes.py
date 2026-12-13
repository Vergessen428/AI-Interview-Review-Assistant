"""Reconstruct what a reviewed round verifies about previously observed answers."""
from collections import defaultdict

from .action_validation import action_target, ignored_action, interview_day, practice_material, validate_action_evidence
from .conversion_formula import conversion_event, formula_observation
from .growth_comparison import actionable_step, is_only_measurement_limit
from .probe_scope import scope_for_answer
from .question_evidence import question_text
from .review_identity import stable_id


DEFINITION = "metrics_experiment__definition"


def _source(record, question, turns, line, quote):
    if not question.get("question_id"):
        return None
    turn = next((t for t in turns if t["line"] == line and t["role"] == "candidate" and quote in t["text"]), None)
    if not turn:
        return None
    return {**{k: record.get(k, "") for k in ("company", "role", "round_name", "date")},
            "interview_id": record["id"], "question_id": question["question_id"], "question": turns[0]["text"],
            "stage": turn["stage"], "line": line, "evidence": quote, "turns": turns}


def _track(tracks, key, title, gap_key, practice):
    return tracks.setdefault((practice, key), {"target_key": key, "title": title, "gap_key": gap_key,
                                               "action_target_keys": [], "observations": []})


def _observe(track, source, status, explanation, available, published_by=None):
    track["observations"].append((source, status, explanation, available, published_by or source["interview_id"]))


def _formula_tracks(records, indices, tracks, overrides):
    override = overrides.get(DEFINITION) or {}
    if isinstance(override, dict) and override.get("ignored"):
        return
    anchors = {}
    observations = []
    for row in records:
        questions, gaps, _ = indices[id(row)]
        by_event = defaultdict(list)
        for opening, (question, turns) in questions.items():
            event = conversion_event(opening)
            if event:
                by_event[event].append((question, turns))
        for event, candidates in by_event.items():
            if len(candidates) != 1:
                continue
            question, turns = candidates[0]
            observed = formula_observation(event, turns)
            if not observed:
                continue
            status, turn = observed
            if status == "prompted":
                if scope_for_answer(question.get("follow_up_scope"), turns, turn["line"]) == "new_condition":
                    continue
            source = _source(row, question, turns, turn["line"], turn["text"])
            if not source:
                continue
            cohort = practice_material(row)
            issue = (cohort, event)
            if status == "recurring" and any(tag == DEFINITION and ref["line"] == turn["line"]
                                               for (tag, _), (_, ref) in gaps.items()):
                anchors.setdefault(issue, row["date"])
            observations.append((issue, status, source, row["date"]))
    for issue, status, source, day in observations:
        if issue not in anchors or day < anchors[issue]:
            continue  # A formula alone cannot nominate an unreviewed historical weakness.
        cohort, event = issue
        track = _track(tracks, "user-conversion:" + event, event + "转化率的分母口径", DEFINITION, cohort)
        explanation = {"recurring": f"本次首答仍用{event}人数除以页面访问或浏览次数，同一个人多次访问会重复计入分母。",
                       "first_answer": f"本次首答已经用去重用户数计算{event}转化率的分子和分母。",
                       "prompted": f"追问后明确说出，{event}转化率的分子、分母都按去重用户数计算。"}[status]
        _observe(track, source, status, explanation, day)


def _same_step_tracks(records, indices, tracks):
    """Same original question, same endorsed step; only timing can be inferred."""
    candidates = defaultdict(list)
    for row in records:
        questions, _, _ = indices[id(row)]
        for opening, (question, turns) in questions.items():
            seen = set()
            for turn in turns:
                quote = turn["text"]
                if quote in seen or not actionable_step(question, turns, turn):
                    continue
                seen.add(quote)
                source = _source(row, question, turns, turn["line"], quote)
                if source:
                    candidates[(practice_material(row), opening, quote)].append(source)
    for (cohort, opening, quote), sources in candidates.items():
        anchor = next((s for s in sources if s["stage"] == "supplement"), None)
        if not anchor:
            continue
        later = [s for s in sources if s["date"] > anchor["date"]]
        if not later:
            continue
        track = _track(tracks, stable_id("step", opening, quote), opening, "", cohort)
        for source in later:
            if source["date"] == later[0]["date"]:
                for before in sources:
                    if before["date"] == anchor["date"]:
                        when = "first_answer" if before["stage"] == "first_answer" else "prompted"
                        _observe(track, before, when, "", source["date"], source["interview_id"])
            status = "first_answer" if source["stage"] == "first_answer" else "prompted"
            explanation = (f"本次在首答中说出「{quote}」。" if status == "first_answer" else
                           f"本次在追问后的补答中说出「{quote}」。")
            _observe(track, source, status, explanation, source["date"])


def _linked_gaps(records, sources, groups, tracks):
    """Promote a recurrence only on the date the second supporting exchange exists."""
    lookup = {r["id"]: r for r in records}
    for tag, group in groups.items():
        for current, link in group["_links"]:
            if link.get("confirmation_source") == "checked_formula":
                continue  # The narrower formula track also recognises corrections.
            previous_id = link.get("interview_id")
            if not isinstance(previous_id, str):
                continue
            previous, row = lookup.get(previous_id), lookup.get(current["interview_id"])
            reason = str(link.get("reason") or "").strip()
            if not previous or not row or previous["date"] >= row["date"] or practice_material(previous) != practice_material(row):
                continue
            if not reason or reason in (tag, group["title"]):
                continue
            earlier = sources.get((previous_id, tag, str(link.get("evidence") or "").strip()))
            latest = sources.get((row["id"], tag, current["evidence"]))
            if not earlier or not latest or any(is_only_measurement_limit(s["evidence"]) for s in (earlier, latest)):
                continue
            track = _track(tracks, stable_id("issue", tag, reason), group["title"], tag, practice_material(row))
            _observe(track, earlier, "recurring", reason, row["date"], row["id"])
            _observe(track, latest, "recurring", reason, row["date"])


def _action_tracks(records, indices, tracks, overrides):
    targets = {}
    for row in records:
        questions, _, checks = indices[id(row)]
        cohort = practice_material(row)
        for key, checked in checks.items():
            track, target = targets.get((cohort, key), (None, None))
            if not track or not checked or track["origin_date"] >= row["date"]:
                continue
            question, turns = questions[question_text(checked["question"])]
            checked = validate_action_evidence(target, checked, turns)
            if not checked:
                continue
            ref = checked["source"]
            source = _source(row, question, turns, ref["line"], ref["quote"])
            if source:
                status = ("partial" if checked["result"] == "partial" else
                          "first_answer" if ref["stage"] == "first_answer" else "prompted")
                _observe(track, source, status, checked["reason"], row["date"])
        for action in row["review"].get("action_plan") or []:
            if not isinstance(action, dict) or ignored_action(action, overrides):
                continue
            target = action_target(row, action, questions)
            if not target:
                continue
            tags = [t for t in action.get("source_gap_ids") or [] if isinstance(t, str) and t != "other"]
            question, turns = questions[question_text(target["question"])]
            ref = target["source"]
            source = _source(row, question, turns, ref["line"], ref["quote"])
            if source:
                key = target["target_key"]
                track = _track(tracks, key, target["action"], tags[0] if len(tags) == 1 else "", cohort)
                track.update(origin_date=row["date"], action_target_keys=[key])
                targets[(cohort, key)] = (track, target)
                _observe(track, source, "baseline", "", row["date"])


def interview_changes(reviewed, indices, gap_groups, overrides):
    records = [r for r in reviewed if r.get("id") and interview_day(r)]
    tracks = {}
    _formula_tracks(records, indices, tracks, overrides)
    _same_step_tracks(records, indices, tracks)
    gap_sources = {}
    for row in records:
        questions, gaps, _ = indices[id(row)]
        by_line = {t["line"]: (q, turns) for q, turns in questions.values() for t in turns if t["role"] == "candidate"}
        for (tag, quote), (_, ref) in gaps.items():
            if ref["line"] in by_line:
                gap_sources[(row["id"], tag, quote)] = _source(row, *by_line[ref["line"]], ref["line"], quote)
    _linked_gaps(records, gap_sources, gap_groups, tracks)
    _action_tracks(records, indices, tracks, overrides)

    result = {}
    dates = defaultdict(set)
    for row in records:
        dates[practice_material(row)].add(row["date"])
    for row in records:
        cohort, cutoff = practice_material(row), row["date"]
        last_date = max((d for d in dates[cohort] if d < cutoff), default=None)
        changes = []
        for (practice, _), track in tracks.items():
            if cohort != practice:
                continue
            entries = [e for e in track["observations"] if e[3] < cutoff or (e[3], e[4]) == (cutoff, row["id"])]
            prior = sorted((e for e in entries if e[0]["date"] < cutoff), key=lambda e: e[0]["date"])
            if not prior:
                continue
            before, previous_status = prior[-1][:2]
            # A tied date cannot pick a unique "previous answer".
            if any(e[0]["date"] == before["date"] and e[0]["interview_id"] != before["interview_id"] for e in prior):
                continue
            current = [e for e in entries if e[0]["interview_id"] == row["id"]]
            after, status, explanation = None, "unverified", "本场还没有可核对这一步的问答。"
            if current:
                lines = {e[0]["line"] for e in current}
                if len(lines) != 1:
                    continue
                after, status, explanation = current[0][:3]
            elif previous_status == "baseline" and before["date"] != last_date:
                # Include the previous round's open targets, without re-listing every older exercise.
                continue
            else:
                question, turns = indices[id(row)][0].get(question_text(before["question"]), ({}, []))
                first = next((t for t in turns if t["stage"] == "first_answer"), None)
                if first:
                    after = _source(row, question, turns, first["line"], first["text"])
                    explanation = "这次问到了同一原题，现有证据还不能确认这一步是否完成。"
            if status == "unverified":
                if previous_status == "first_answer":
                    explanation += "上次已在首答中说出。"
                elif previous_status == "prompted":
                    explanation += "上次是在追问后的补答中说出。"
            elif track["target_key"].startswith("step-"):
                when = "首答" if previous_status == "first_answer" else "追问后的补答"
                explanation = f"上次在{when}中说出这一步。" + explanation
            past = {(e[0]["interview_id"], e[0]["line"]): e[0] for e in prior if e[1] == "recurring"}
            changes.append({**{k: track[k] for k in ("target_key", "title", "gap_key", "action_target_keys")},
                            "before": before, "after": after, "prior_status": previous_status, "practice_material": cohort,
                            "past_sources": list(past.values()) if len({k[0] for k in past}) >= 2 else [],
                            "status": status, "explanation": explanation})
        if changes or last_date:
            result[row["id"]] = sorted(changes, key=lambda c: (c["status"] == "unverified", not c["past_sources"]))
    return result

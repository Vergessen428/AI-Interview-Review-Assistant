"""Bind model interpretations to the interview turns supplied for this report."""

import re
from datetime import date

from .pm_skills import PM_SKILLS
from .question_evidence import question_exchanges, question_text


_SKILL_IDS = {label: skill["id"] for skill in PM_SKILLS for label in (skill["id"], skill["name"])}


def report_exchanges(interview):
    questions = [q for q in interview["review"].get("questions") or [] if isinstance(q, dict)]
    turns_by_question = question_exchanges(interview.get("transcript", ""), questions)
    exchanges = []
    # Keep complete speaker turns together. Partial answers can reverse a diagnosis.
    remaining_chars = 6000
    for question, turns in zip(questions, turns_by_question):
        if not turns or not any(t["stage"] == "first_answer" for t in turns):
            continue
        size = sum(len(t["text"]) + 100 for t in turns)
        if size > remaining_chars:
            continue
        remaining_chars -= size
        exchanges.append({
            "source_id": "%s:Q%s" % (interview["id"], turns[0]["line"]),
            "interview_id": interview["id"],
            "question_id": question.get("question_id") or question.get("id", ""),
            "company": interview.get("company", ""),
            "role": interview.get("role", ""),
            "round_name": interview.get("round_name", ""),
            "date": interview.get("date", ""),
            "skills": question.get("skills", []),
            "turns": turns,
        })
    return exchanges


def _cited_exchange(citation, sources):
    if not isinstance(citation, dict):
        return None
    source_id = str(citation.get("source_id") or "")
    line = citation.get("line")
    source = sources.get(source_id)
    if source is None and isinstance(line, int) and source_id.endswith(":L%d" % line):
        # Some providers use the candidate line as an address. Resolve it only
        # when that exact interview line belongs to a single supplied exchange.
        interview_id = source_id.rsplit(":", 1)[0]
        matches = [s for s in sources.values() if s["interview_id"] == interview_id
                   and any(t["line"] == line and t["role"] == "candidate" for t in s["turns"])]
        source = matches[0] if len(matches) == 1 else None
    if not source:
        return None
    # Resolve a candidate line to its source. The model cannot supply its own
    # quote, role, line order or an excerpt from a different question.
    for turn in source["turns"]:
        if turn["role"] == "candidate" and turn["line"] == citation.get("line"):
            return {**source, "cited_line": turn["line"]}
    return None


def _interview_order(first, second):
    """Use actual interview dates, or explicit rounds for the same role and company."""
    try:
        a, b = (date.fromisoformat(str(row.get("date") or "")) for row in (first, second))
        if a != b:
            return 1 if a < b else -1
    except ValueError:
        pass
    if not first.get("company") or not first.get("role"):
        return 0
    if (first["company"], first["role"]) != (second.get("company"), second.get("role")):
        return 0
    rounds = []
    for source in (first, second):
        label = str(source.get("round_name") or "")
        match = re.search(r"第?([一二三四五六七八九1-9])(?:轮|面)|round\s*([1-9])", label, re.I)
        if not match:
            return 0
        digit = match[1] or match[2]
        rounds.append(int(digit) if digit.isdigit() else "一二三四五六七八九".index(digit) + 1)
    return (rounds[0] < rounds[1]) - (rounds[0] > rounds[1])


def _task_skills(exchange):
    labels = exchange.get("skills")
    if not isinstance(labels, list):
        return set()
    return {_SKILL_IDS[label] for label in labels if isinstance(label, str) and label in _SKILL_IDS}


def _conflicting_tasks(before, after):
    if question_text(before["turns"][0]["text"]) == question_text(after["turns"][0]["text"]):
        return False
    first, second = _task_skills(before), _task_skills(after)
    if not first or not second:
        return False  # Older reviews can omit the skills entirely.
    return not ((first & second) - {"structured_communication"})


def answer_comparisons(items, sources):
    results = []
    seen = set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        before = _cited_exchange(item.get("before"), sources)
        after = _cited_exchange(item.get("after"), sources)
        if not before or not after or before["interview_id"] == after["interview_id"]:
            continue
        if _conflicting_tasks(before, after):
            continue
        order = _interview_order(before, after)
        if order < 0:
            continue
        key = (before["source_id"], after["source_id"])
        title, reading, action = (str(item.get(k) or "").strip() for k in ("title", "interpretation", "next_step"))
        if key in seen or not all((title, reading, action)):
            continue
        if order == 0:
            stages = []
            for source in (before, after):
                cited = next(t for t in source["turns"] if t["line"] == source["cited_line"])
                stages.append("首答" if cited["stage"] == "first_answer" else "追问后的补答")
            reading = "两场的先后顺序待确认。第一份原话出自%s，第二份出自%s。" % tuple(stages)
            title = "同类问题的两次回答"
        results.append({
            "chronological": order > 0,
            "title": title[:300], "interpretation": reading[:1000], "next_step": action[:500],
            "sources": [before, after],
        })
        seen.add(key)
        if len(results) == 4:
            break
    return results


def recurring_pattern(gap, model_patterns):
    """Accept a semantic match only with a concrete reason and two checked sources."""
    status = gap.get("status")
    if status not in ("compare", "recurring"):
        return None
    tag = gap.get("canonical_gap_id") or gap.get("gap_key")
    if status == "recurring":
        sources = gap.get("repeated_sources") or []
        reason = gap.get("repeat_reason", "")
        recommendation = ""
    else:
        eligible = {(s["interview_id"], s["evidence"]): s for s in gap.get("sources", [])
                    if s.get("evidence_status") == "verified" and s.get("interview_id") and s.get("evidence")}
        for pattern in model_patterns if isinstance(model_patterns, list) else []:
            if not isinstance(pattern, dict) or pattern.get("gap_key") != gap.get("gap_key"):
                continue
            reason = str(pattern.get("common_reason") or "").strip()
            citations = pattern.get("sources")
            if not reason or reason in (tag, gap.get("title")) or not isinstance(citations, list):
                continue
            refs = [(str(c.get("interview_id", "")), str(c.get("evidence", ""))) for c in citations if isinstance(c, dict)]
            if not refs or any(ref not in eligible for ref in refs) or len({ref[0] for ref in refs}) < 2:
                continue
            sources = [eligible[ref] for ref in dict.fromkeys(refs)]
            recommendation = str(pattern.get("recommendation") or "").strip()[:1000]
            break
        else:
            return None
    interviews = {s.get("interview_id") for s in sources if s.get("interview_id")}
    if len(interviews) < 2 or not reason:
        return None
    return {
        "confirmation_source": "interview_review" if status == "recurring" else "report_comparison",
        "skill": tag or gap.get("title"), "reason": reason[:700],
        "sources": sources, "occurrences": len(sources), "interview_count": len(interviews),
        "recommendation": recommendation,
    }

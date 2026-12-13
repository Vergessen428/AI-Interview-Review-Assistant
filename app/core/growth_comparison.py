"""Bind model interpretations to the interview turns supplied for this report."""

import re
from datetime import date
from difflib import SequenceMatcher

from .probe_scope import probe_for_answer, scope_for_answer, verified_probe_scopes
from .pm_skills import PM_SKILLS
from .question_evidence import candidate_quote, question_exchanges, question_text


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
            "application_id": interview.get("application_id", ""),
            "company": interview.get("company", ""),
            "role": interview.get("role", ""),
            "round_name": interview.get("round_name", ""),
            "date": interview.get("date", ""),
            "skills": question.get("skills", []),
            "follow_up_scope": verified_probe_scopes(question.get("follow_up_scope"), turns),
            "review_quote": candidate_quote(question.get("evidence"), turns),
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
    """Dates establish order across jobs. Round numbers only compare within one application."""
    try:
        a, b = (date.fromisoformat(str(row.get("date") or "")) for row in (first, second))
        if a != b:
            return 1 if a < b else -1
    except ValueError:
        pass
    if not first.get("application_id") or first["application_id"] != second.get("application_id"):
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


# Limit automatic timing feedback to an actionable statement the candidate actually endorsed.
# Other statements remain available for comparison in context, e.g. two admissions of uncertainty.
_ACTION = re.compile(r"比较|对比|分[组流层]|拆[分解]|验[证算]|分析|设计|设[定置]|检[查验]|衡量|评估|统计|"
                     r"核[查对]|确[认定]|筛[选查]|收集|访谈|联系|协调|排序|追踪|跟踪|监测|暂停|停止|回滚|"
                     r"compare|measure|test|analy[sz]e|interview|segment|prioriti[sz]e", re.I)
_DISAVOWED = re.compile(
    r"(?:不|没[有能]?|尚未|从未|无法)(?:太)?(?:知道|清楚|确定|明白|掌握|想到|办法|做过)|"
    r"(?:不会|不做|没有|不用|不需要|并未|无法).{0,10}(?:对照|分组|分流|实验|" + _ACTION.pattern + r")|"
    r"(?:提示|提醒)下|(?:按|根据)(?:你|您|面试官)的(?:提|建)|\b(?:not|never|cannot|can't|don't know)\b", re.I,
)
_AUTONOMY = re.compile(r"主动|独立|自行|无需(?:追问|提示)|不[再用]等(?:待)?(?:追问|提示)")
_PROGRESS = re.compile(r"进步|提升|改善|改进了|更有|更好|掌握了|更成熟")


def _question_cues(source, quote):
    """Conservative lexical check for a method already supplied in the opening question."""
    if not quote:
        return False
    question = question_text(source["turns"][0]["text"]).lower()
    overlap = SequenceMatcher(None, question, quote.lower(), autojunk=False).find_longest_match()
    repeated = quote[overlap.b:overlap.b + overlap.size]
    return overlap.size >= (3 if re.search(r"[\u3400-\u9fff]", repeated) else 12)


def _actionable_quote(source):
    ref = source.get("review_quote") or {}
    quote = ref.get("quote") or ""
    if len(quote.strip(" 。.!！?？")) < 8 or not _ACTION.search(quote):
        return False
    turn = next((t for t in source["turns"] if t["line"] == ref.get("line")), None)
    return bool(turn and not _DISAVOWED.search(turn["text"])
                and (turn["stage"] != "first_answer" or not _question_cues(source, quote)))


def actionable_step(question, turns, turn):
    """Recognise a complete, endorsed candidate step for exact cross-round replay."""
    if turn["role"] != "candidate" or scope_for_answer(question.get("follow_up_scope"), turns, turn["line"]) == "new_condition":
        return False
    return _actionable_quote({"review_quote": {"line": turn["line"], "quote": turn["text"]}, "turns": turns})


def _shared_quote_comparisons(sources):
    """Locate a specific cited step even when equal scores hide a change in timing."""
    groups = {}
    for source in sources.values():
        ref = source.get("review_quote") or {}
        quote = ref.get("quote", "")
        if (not _actionable_quote(source)
                or scope_for_answer(source.get("follow_up_scope"), source["turns"], ref.get("line")) == "new_condition"):
            continue
        key = (question_text(source["turns"][0]["text"]), quote)
        groups.setdefault(key, []).append(source)
    pairs = {}
    for (_, quote), group in groups.items():
        # Adjacent observations keep a long sequence readable and avoid quadratic pairs.
        ordered = sorted(group, key=lambda s: s.get("date") or "")
        for before, after in zip(ordered, ordered[1:]):
            order = _interview_order(before, after)
            if before["interview_id"] == after["interview_id"] or order == 0:
                continue
            if order < 0:
                before, after = after, before
            earlier, latest = before["review_quote"], after["review_quote"]
            if earlier["stage"] != "supplement":
                continue
            if latest["stage"] == "first_answer":
                title = "原本追问后补充的内容进入了首答"
                reading = "上一次在追问后补充「%s」，这一次在首答主动说出了同一句话。" % quote
                practice = "下次首答继续说明「%s」，再用一句话交代它怎样帮助你作判断。" % quote
            else:
                title = "同一步骤两次都在追问后说出"
                reading = "两场都在追问后的补答中说到「%s」。" % quote
                practice = "重答原题。若原问已经要求这一步，在首答说明「%s」；若追问增加条件，再按新条件作答。" % quote
            pairs[(before["source_id"], after["source_id"])] = {
                "before": {"source_id": before["source_id"], "line": earlier["line"]},
                "after": {"source_id": after["source_id"], "line": latest["line"]},
                "title": title, "interpretation": reading, "next_step": practice,
            }
    return pairs


def answer_comparisons(items, sources):
    results = []
    seen = set()
    anchors = _shared_quote_comparisons(sources)
    proposals = (items if isinstance(items, list) else []) + list(anchors.values())
    for item in proposals:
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
        probes = [probe_for_answer(src.get("follow_up_scope"), src["turns"], src["cited_line"]) or {}
                  for src in (before, after)]
        if any(probe.get("kind") == "new_condition" for probe in probes):
            # Two answers to the same newly posed scenario can still be compared
            # on substance. Their timing cannot show a failure to answer the opening.
            if (not all(probe.get("kind") == "new_condition" for probe in probes)
                    or question_text(probes[0]["probe"]) != question_text(probes[1]["probe"])
                    or re.search(r"首答|开头|首次回答|提示|靠追问|追问后才|主动|独立", title + reading + action)):
                continue
        anchor = anchors.get(key)
        if anchor:
            matched_lines = (before["cited_line"], after["cited_line"]) == (anchor["before"]["line"], anchor["after"]["line"])
            before["cited_line"], after["cited_line"] = anchor["before"]["line"], anchor["after"]["line"]
            title, reading = anchor["title"], anchor["interpretation"]
            if not matched_lines or re.search(r"(?:引导|让|追问|指导|询问)候选人", action):
                action = anchor["next_step"]
        elif order > 0 and (_AUTONOMY.search(reading) or _PROGRESS.search(reading)):
            turn = next(t for t in after["turns"] if t["line"] == after["cited_line"])
            if _DISAVOWED.search(turn["text"]):
                continue
            if _AUTONOMY.search(reading) and (turn["stage"] != "first_answer" or _question_cues(after, turn["text"])):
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


# A statement about the limits of an observation cannot by itself show that
# neglecting a measurement was a mistake. Keep explicit admissions in scope.
_LIMITED_EFFECT = re.compile(
    r"(?:没有证据(?:能)?(?:说|说明|证明)|说不了|(?:不能|无法|不足以)(?:据此|直接)?(?:判断|证明|说明|推断))"
    r"[^。！？]{0,55}(?:报名|留存|增长|涨了|增量|转化|收入|效果|影响|提升|贡献)"
    r"|(?:长期|后续|续费|复购|流失|留存|退订)[^。！？]{0,35}(?:看不到|无法观测|观察不到|尚未发生)"
    r"|(?:不知道|尚不清楚|还不确定)[^。！？]{0,28}(?:损失|带来|增加|减少)多少[^。！？]{0,12}(?:报名|收入|用户|转化|留存)"
)
_OBSERVABLE_OMISSION = re.compile(
    r"(?:漏(?:做|记|掉|算|了)|忘(?:记|了)|忽略|疏忽|本应|本该|本来(?:可以|应该))"
    r"|(?:没(?:有)?|未)(?:去|能及时)?(?:设置?|留(?:出|下)?|做|记录|跟踪|收集|验证|埋)"
    r"(?:.{0,10})(?:对照|指标|分组|实验|埋点|分母|基线|数据|影响|结果)"
    r"|(?:直接归因|因此认定|所以认定|归功于|只看(?:了)?(?:总量|总数|报名人数|DAU))", re.I
)


def is_only_measurement_limit(quote):
    text = str(quote or "")
    return bool(_LIMITED_EFFECT.search(text) and not _OBSERVABLE_OMISSION.search(text))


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
                    if s.get("evidence_status") == "verified" and s.get("interview_id") and s.get("evidence")
                    and not is_only_measurement_limit(s["evidence"])}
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
    if len(interviews) < 2 or not reason or any(is_only_measurement_limit(s.get("evidence")) for s in sources):
        return None
    return {
        "confirmation_source": (gap.get("confirmation_source") or "interview_review") if status == "recurring" else "report_comparison",
        "skill": tag or gap.get("title"), "reason": reason[:700],
        "sources": sources, "occurrences": len(sources), "interview_count": len(interviews),
        "recommendation": recommendation,
    }

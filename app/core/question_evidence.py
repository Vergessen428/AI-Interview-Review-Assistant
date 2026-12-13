"""Locate explicit speaker turns in the uploaded transcript, retaining source lines."""
import re
from collections import Counter, defaultdict

_TURN = re.compile(
    r"^(?:(?:[-*+] |\d+[.)] )\s*)?(?:\[\d{1,2}:\d{2}(?::\d{2})?\]\s*)?"
    r"(?:\*\*|__)?(?:说话人\s*\d+\s*[（(]\s*)?(面试官(?:追问)?|提问者|追问|问|Q|interviewer|候选人|应聘者|求职者|我|回答|答|A|candidate)"
    r"\s*[）)]?(?:\*\*|__)?\s*[:：](?:\*\*|__)?\s*(.*)$", re.I,
)
_SRT_TIME = r"\d{2}:\d{2}:\d{2}[,.]\d{3}"
_SRT_TIMELINE = re.compile(rf"^{_SRT_TIME}\s*-->\s*{_SRT_TIME}(?:\s+.*)?$")
_PROBE_WORDING = re.compile(r"^(?:为什么(?:呢|这么说|这样做)?$|(?:那|那么)?(?:具体呢|然后呢|还有呢|比如呢)$"
                           r"|(?:你刚才|刚刚提到|你说的|你提到的|就这一点)"
                           r"|(?:能否|能不能|可以|能|请)?再?(?:展开|具体说|详细说|举个例子))")
_INTERVIEWERS = {"面试官", "面试官追问", "提问者", "追问", "问", "q", "interviewer"}


# Older clients appended generated questions and retrospective answers as Q/A.
# Only a standalone, reserved section header is a boundary, never inline words.
_NOTE_HEADER = re.compile(r"(?m)^[ \t\ufeff]*【面后速记】[ \t\r]*$")


def split_material(transcript):
    text = str(transcript or "")
    marker = _NOTE_HEADER.search(text)
    if marker:
        return text[:marker.start()].rstrip(), text[marker.end():].strip()
    return text, None


def transcript_turns(transcript):
    turns = []
    lines = split_material(transcript)[0].lstrip("\ufeff").splitlines()
    for line, raw in enumerate(lines, 1):
        raw = raw.strip()
        if _SRT_TIMELINE.fullmatch(raw):
            continue
        if raw.isdecimal() and line < len(lines) and _SRT_TIMELINE.fullmatch(lines[line].strip()):
            continue
        if not raw:
            continue
        match = _TURN.match(raw)
        speaker, text = (match[1].lower(), match[2].strip()) if match else ("", raw)
        role = "unknown"
        if speaker:
            role = "interviewer" if speaker in _INTERVIEWERS else "candidate"
        turns.append({"role": role, "text": text, "line": line, "speaker": speaker})
    return turns


def question_text(text):
    text = str(text or "").strip()
    labelled = _TURN.match(text)
    if labelled and labelled[1].lower() in _INTERVIEWERS:
        text = labelled[2]
    return re.sub(r"\s+", "", text).rstrip("？?。.")


def labelled_question_outline(transcript):
    """Recognize a dialogue that consistently distinguishes main questions from explicit probes."""
    if not isinstance(transcript, str) or "追问" not in transcript:
        return []
    turns = transcript_turns(transcript)
    if not turns or turns[0]["role"] != "interviewer" or any(t["role"] == "unknown" for t in turns):
        return []
    outline = []
    titles = set()
    marked_probe = False
    for index, turn in enumerate(turns):
        if turn["role"] != "interviewer":
            continue
        if index + 1 == len(turns) or turns[index + 1]["role"] != "candidate" or not turns[index + 1]["text"]:
            return []
        if turn["speaker"] in {"面试官追问", "追问"}:
            if not outline:
                return []
            marked_probe = True
            continue
        title = question_text(turn["text"])
        if (not title or not turn["text"].endswith(("？", "?")) or len(turn["text"]) > 500
                or title in titles or _PROBE_WORDING.match(title)):
            return []
        answer = turns[index + 1]
        titles.add(title)
        outline.append({"line": turn["line"], "question": turn["text"], "answer_line": answer["line"],
                        "first_answer": answer["text"]})
    return outline if marked_probe and len(outline) >= 2 else []


def complete_block_questions(transcript, questions, outline=None):
    """Restore omitted openings only when the author clearly separates questions and labels probes."""
    if not isinstance(transcript, str) or "追问" not in transcript:
        return questions
    transcript = split_material(transcript)[0]
    outline = outline or labelled_question_outline(transcript)
    if outline:
        blocks = {question_text(item["question"]): (item["question"], item["first_answer"]) for item in outline}
        return _restore_openings(questions, blocks, authored=True)
    paragraphs = re.split(r"\n[ \t\r]*\n", transcript)
    if len(paragraphs) < 2:
        return questions
    blocks = {}
    marked_probe = False
    for paragraph in paragraphs:
        turns = transcript_turns(paragraph)
        if not any(t["role"] == "interviewer" for t in turns):
            continue  # A title or a note outside the conversation.
        opener = turns[0]
        if (len(turns) < 2 or opener["role"] != "interviewer" or opener["speaker"] in {"追问", "面试官追问"}
                or turns[1]["role"] != "candidate" or not turns[1]["text"]
                or not opener["text"].endswith(("？", "?")) or len(opener["text"]) > 500):
            return questions
        title = question_text(opener["text"])
        if title in blocks:
            return questions
        for turn in turns[1:]:
            if turn["role"] == "candidate":
                continue
            if turn["speaker"] not in {"面试官追问", "追问"}:
                return questions  # An unlabelled follow-up or another topic may share this paragraph.
            marked_probe = True
        blocks[title] = (opener["text"], turns[1]["text"])
    if not marked_probe or len(blocks) < 2:
        return questions
    return _restore_openings(questions, blocks)


def _restore_openings(questions, blocks, authored=False):
    by_title = {question_text(q.get("question")): q for q in questions}
    if len(by_title) != len(questions) or (not authored and not by_title.keys() <= blocks.keys()):
        return questions
    missing = {title for title in blocks.keys() - by_title.keys() if authored or not _PROBE_WORDING.match(title)}
    if not missing:
        return questions
    result = []
    for title, (opening, first_answer) in blocks.items():
        if title in missing:
            result.append({"question": opening, "question_origin": "transcript", "score": None,
                           "evidence": first_answer[:1000], "evidence_quality": "verified", "next_practice": ""})
        elif title in by_title:
            row = by_title[title]
            if isinstance(row.get("follow_up_questions"), list):
                row = {**row, "follow_up_questions": [q for q in row["follow_up_questions"] if question_text(q) not in missing]}
            result.append(row)
    # Keep unmatched historical rows addressable, including any attempts owned by the user.
    result.extend(q for q in questions if question_text(q.get("question")) not in blocks)
    return result


def question_exchanges(transcript, questions):
    """Match a unique original question. Stop at any unassigned interviewer turn."""
    turns = transcript_turns(transcript)
    starts = defaultdict(list)
    for i, turn in enumerate(turns):
        if turn["role"] == "interviewer":
            starts[question_text(turn["text"])].append(i)
    titles = [question_text(q.get("question")) for q in questions]
    counts = Counter(titles)
    exchanges = []
    for question, title in zip(questions, titles):
        exchange = []
        exchanges.append(exchange)
        if not title or len(starts[title]) != 1 or counts[title] != 1:
            continue
        start = starts[title][0]
        followups = question.get("follow_up_questions")
        declared = {question_text(q) for q in followups if isinstance(q, str)} if isinstance(followups, list) else set()
        stage = "question"
        for i in range(start, len(turns)):
            turn = turns[i]
            if turn["role"] == "unknown":
                break
            if i > start and turn["role"] == "interviewer":
                next_title = question_text(turn["text"])
                if next_title in counts or (turn["speaker"] not in {"面试官追问", "追问"} and next_title not in declared):
                    break
                stage = "follow_up"
            elif turn["role"] == "candidate":
                stage = "supplement" if stage in {"follow_up", "supplement"} else "first_answer"
            exchange.append({**turn, "stage": stage})
    return exchanges


# Rating labels can be valid scores, but cannot explain a score.
_BARE_RATING = re.compile(
    r"(?:(?:本题|综合|模型|回答|评分|评语|得分|评价|分数|score|rating|assessment|grade)"
    r"|(?:表现|整体)?(?:不错|良好|很好|优秀|一般|合格|中等|符合预期|好)"
    r"|(?:回答|思路|逻辑|表达)(?:非常|比较|较为|较|很|相对)?(?:清晰|清楚|完整|流畅|全面)"
    r"|[零一二三四五六七八九十百\d/／.·:：,，;；（）()\s星分级★☆⭐。!！+％%“”'＂-])+", re.I)
_EMPTY_FEEDBACK = {"暂无", "无", "null", "none", "n/a", "good", "excellent", "fair"}


def has_explanation(value):
    if not isinstance(value, str):
        return False
    text = value.strip().strip('"').rstrip("。！!").strip()
    return bool(any(char.isalnum() for char in text) and text.lower() not in _EMPTY_FEEDBACK
                and not _BARE_RATING.fullmatch(text))


def mark_incomplete_assessment(question):
    """Keep the original source independently of whether its interpretation is usable."""
    value = question.get("assessment")
    if not has_explanation(value) and (value not in (None, "") or question.get("score") is not None
                                       or question.get("first_answer_source") or question.get("question_origin") == "transcript"):
        if value not in (None, "") or question.get("score") is not None:
            question.setdefault("unexplained_assessment", {"assessment": value, "score": question.get("score")})
        question.update(assessment="", score=None, assessment_status="needs_explanation")


def needs_assessment_repair(question):
    return (question.get("assessment_status") == "needs_explanation" or
            (bool(question.get("assessment")) and not question.get("evidence_source")
             and question.get("evidence_quality") in {"missing", "unverified"}))


def first_answer_source(exchange):
    """The actual first answer remains readable even if the model paraphrases its evidence."""
    turn = next((t for t in exchange if t["stage"] == "first_answer" and t["text"]), None)
    return {"line": turn["line"], "role": "candidate", "stage": "first_answer", "quote": turn["text"]} if turn else None


def candidate_quote(quote, exchange):
    """Return a source line only for a verbatim quote from this candidate's answer."""
    quote = str(quote or "").strip()
    citation = re.match(r"^\[L([1-9][0-9]{0,5})\]\s*", quote)
    if citation:
        exchange = [turn for turn in exchange if turn["line"] == int(citation[1])]
        quote = quote[citation.end():]
    labelled = _TURN.match(quote)
    if labelled:
        if labelled[1].lower() in _INTERVIEWERS:
            return None
        quote = labelled[2].strip()
    if not any(char.isalnum() for char in quote):
        return None
    matches = [turn for turn in exchange if turn["role"] == "candidate" and quote in turn["text"]]
    if len(matches) == 1:
        return {"line": matches[0]["line"], "role": "candidate", "stage": matches[0]["stage"], "quote": quote}
    return None


MISSING_EVIDENCE = "（无转写原文可佐证）"


def _evidence_normalise(text: str) -> str:
    """Strip timestamps, quotes and whitespace so quotes can be matched against the transcript."""
    text = re.sub(r"\[\d{1,2}:\d{2}(?::\d{2})?\]", " ", text)
    text = re.sub(r"[\"'“”‘’《》「」\s]", "", text)
    return text


def performance_quote_locator(transcript):
    """Resolve a score citation to a single candidate turn, or a line of unlabelled notes."""
    turns = transcript_turns(transcript)
    labelled = any(t["role"] != "unknown" for t in turns)
    lines = {t["line"]: t["text"] for t in turns if not labelled or t["role"] == "candidate"}

    def locate(raw_quote, source_line=None, *, recover_line=False):
        quote = str(raw_quote or "").strip()[:1000]
        if not quote or quote == MISSING_EVIDENCE:
            return None
        labelled_quote = _TURN.match(quote)
        if labelled_quote:
            if labelled_quote[1].lower() in _INTERVIEWERS:
                return None
            quote = labelled_quote[2].strip()
        needle = _evidence_normalise(quote)
        if len(needle) < 4:
            return None
        if source_line is not None:
            if not re.fullmatch(r"[1-9][0-9]{0,5}", str(source_line)):
                return None
            line = int(source_line)
            candidates = [(line, lines[line])] if line in lines else []
        else:
            candidates = lines.items()
        matches = [(i, value) for i, value in candidates if needle in _evidence_normalise(value)]
        if not matches and source_line is not None and recover_line:
            # A literal, globally unique candidate quote can locate itself even if the
            # model miscounted its line. Repeated phrases and interviewer quotes cannot.
            exact = [t for t in turns if quote in t["text"]]
            if len(exact) == 1 and exact[0]["line"] in lines:
                matches = [(exact[0]["line"], exact[0]["text"])]
        if len(matches) != 1:
            return None
        line, original = matches[0]
        return {"line": line, "role": "candidate" if labelled else "note",
                "quote": quote if quote in original else original}

    return locate


def restore_diagnostic_sources(record):
    """Locate archived diagnostic quotes without changing saved judgments or scores."""
    if record.get("review_stale") or record.get("transcript_cleared") or not record.get("transcript"):
        return
    review = record["review"]
    rows = [*(review.get("strengths") or []), *(review.get("gaps") or [])]
    rows.extend(row for row in review.get("jd_coverage") or []
                if isinstance(row, dict) and row.get("evidence_status") == "observed")
    for skill in review.get("skill_diagnosis") or []:
        if not isinstance(skill, dict):
            continue
        if skill.get("score") is not None:
            rows.append(skill)
        rows.extend(skill.get("gaps") or [])
        rows.extend(d for d in skill.get("dimensions") or [] if isinstance(d, dict)
                    and d.get("score") is not None and d.get("status") in {"observed", "contradicted"})
    locate = None
    for row in rows:
        if not isinstance(row, dict) or "evidence_source" in row:
            continue
        quote = row.get("evidence")
        if not quote or quote == MISSING_EVIDENCE:
            continue
        if locate is None:
            locate = performance_quote_locator(record["transcript"])
        source = locate(quote, row.get("source_line"))
        if source:
            row["evidence_source"] = source


def evidence_verifier(transcript: str):
    """Return a function that keeps an evidence quote only if it is actually in the transcript.

    The model is told to quote verbatim, but it sometimes returns its own commentary. This is the
    hard backend gate: anything that cannot be located in the transcript is replaced with an explicit
    marker instead of being presented as if it were a real quote.
    """
    haystack = _evidence_normalise(split_material(transcript)[0])

    def verify(raw_evidence) -> str:
        evidence = str(raw_evidence or "").strip()[:1000]
        if not evidence:
            return MISSING_EVIDENCE
        if not haystack:
            return MISSING_EVIDENCE
        needle = _evidence_normalise(evidence)
        if len(needle) >= 4 and needle in haystack:
            return evidence
        return MISSING_EVIDENCE

    return verify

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
_INTERVIEWERS = {"面试官", "面试官追问", "提问者", "追问", "问", "q", "interviewer"}


def transcript_turns(transcript):
    turns = []
    lines = str(transcript or "").lstrip("\ufeff").splitlines()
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


def candidate_quote(quote, exchange):
    """Return a source line only for a verbatim quote from this candidate's answer."""
    quote = str(quote or "").strip()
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

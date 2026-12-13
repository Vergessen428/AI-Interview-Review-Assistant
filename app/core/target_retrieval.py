"""Select prior exercises for a review. Retrieval never certifies an outcome."""

import math
import re
import unicodedata
from collections import Counter

from .question_evidence import question_text, transcript_turns


# Lexical retrieval heuristic, not a confidence or performance threshold.
_MIN_SIMILARITY = 0.10


def _terms(text):
    """Binary features prevent repeated words in a long answer inflating its rank."""
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    # Split around common question stems to avoid matching e.g. “你会如何” across topics.
    value = re.sub(r"为什么|是什么|什么|如何|怎样|怎么|请问|你会", " ", value)
    tokens = set(re.findall(r"[a-z][a-z0-9]+", value))
    for run in re.findall(r"[\u3400-\u9fff]+", value):
        tokens.update(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def _queries(transcript):
    # Only labelled Q&A. A probe and the answer to it compete for the same question slot.
    opening = None
    for turn in transcript_turns(transcript):
        if turn["role"] == "unknown":
            opening = None
            continue
        question = turn["role"] == "interviewer"
        if question and turn["speaker"] not in {"面试官追问", "追问"}:
            opening = turn["line"]
        if opening:
            title = question_text(turn["text"]) if question else ""
            yield opening, turn["line"], title, _terms(turn["text"])


def _goal_terms(target):
    criteria = target["success_criteria"]
    fields = (target["action"], target["next_validation"], *(criteria if isinstance(criteria, list) else [criteria]))
    return set().union(*(_terms(value) for value in fields))


def _matches(candidates, queries):
    """Exact question first, then binary TF-IDF cosine; ties retain recency and primary order."""
    goals = [_goal_terms(target) for target, _ in candidates]
    docs = [goals[i] | _terms(target["question"]) for i, (target, _) in enumerate(candidates)]
    frequency = Counter(token for doc in docs for token in doc)
    squared_idf = {term: (1 + math.log((len(docs) + 1) / (count + 1))) ** 2
                   for term, count in frequency.items()}
    # Unseen words still count towards query length. Dropping them lets a long
    # unrelated answer match on just a pair of incidental shared words.
    unseen_idf = (1 + math.log(len(docs) + 1)) ** 2

    def weight(tokens):
        return math.fsum(squared_idf.get(t, unseen_idf) for t in tokens)

    lines = [(opening, line, title, tokens, weight(tokens)) for opening, line, title, tokens in queries]
    matches = []
    for i, doc in enumerate(docs):
        original = question_text(candidates[i][0]["question"])
        doc_weight, goal_weight = weight(doc), weight(goals[i])
        best = 0
        for opening, line, title, tokens, query_weight in lines:
            if title and title == original:
                best = 2  # Above the cosine range.
                match = (best, i, opening, line, "exact_question")
                break
            # An answer can share incidental context with a different question (e.g.
            # “上线前” appears in both scheduling and attribution). For answer-only
            # retrieval require overlap with the actual exercise or success criteria.
            common = (doc if title else goals[i]) & tokens
            if len(common) < 2:
                continue
            norm = doc_weight if title else goal_weight
            similarity = weight(common) / math.sqrt(norm * query_weight)
            if similarity >= _MIN_SIMILARITY and similarity > best:
                best = similarity
                match = (best, i, opening, line, "question_overlap" if title else "answer_overlap")
        if best:
            matches.append(match)
    return sorted(matches, key=lambda m: m[0], reverse=True)


def select_targets(candidates, transcript, limit):
    """Take one best match per question before spending spare slots on additional matches."""
    limit = max(0, min(8, limit))
    queries = list(_queries(transcript))
    ranked = _matches(candidates, queries) if candidates and queries else []
    if not ranked and candidates and queries:
        # A paraphrase may share no words. Allow one recent reference, clearly marked.
        ranked = [(0, 0, None, None, "recent")]
    seen = set()
    first, extra = [], []
    for match in ranked:
        opening = match[2]
        (extra if opening in seen else first).append(match)
        seen.add(opening)

    selected, refs = [], []
    for _, i, _, line, reason in (first + extra)[:limit]:
        target, day = candidates[i]
        selected.append(target)
        refs.append({
            "interview_id": target["interview_id"], "action_id": target["action_id"],
            "target_key": target["target_key"], "date": day, "reason": reason, "line": line,
            "sent_to_model": False,
        })
    return selected, {
        "version": "action-retrieval-1.0", "purpose": "reference_only",
        "candidate_count": len(candidates), "selected_count": len(selected),
        "limit": limit, "selected": refs,
    }

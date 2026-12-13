"""Bind the scope of an interviewer probe to the words available at that moment."""
import re
from collections import Counter


# An archive may have no model assessment of the probe. Only infer scope from
# an expressly added scenario, or a stated case following a simple definition question.
_ADDED = re.compile(r"^(?:(?:现在|再|我再|那我再|我们再)?(?:新增|加|增加|补充)(?:一个|个|一条)?(?:新)?(?:条件|前提|假设|限制)|(?:换个|换一个)(?:场景|情境|假设))[：:，,\s]*(.+?)(?:[。？！；?;]|$)")
_DEFINITION = re.compile(r"^[\w]{1,14}(?:率|指标)(?:的口径)?(?:具体)?(?:怎么算|怎么计算|怎么定义|如何计算|如何定义)[？?]?$")
_CASE = re.compile(r"((?:有人|有些(?:用户|顾客|人)|部分(?:用户|顾客|人)).{2,30}?)[，,。；;]")


def _archive_premise(opening, probe):
    match = _ADDED.search(probe)
    if match:
        return match[1].strip()
    if (_DEFINITION.fullmatch(opening) and not re.search(r"如果|假设|未|没有|排除|对于|考虑|其中|当.+时", opening)
            and ("？" in probe or "?" in probe)):
        match = _CASE.search(probe)
        if match:
            return match[1].strip()
    return ""


def verified_probe_scopes(rows, turns):
    if not turns or turns[0]["stage"] != "question":
        return []
    opening = turns[0]
    rows = [row for row in rows if isinstance(row, dict) and type(row.get("line")) is int] if isinstance(rows, list) else []
    counts = Counter(row["line"] for row in rows)
    by_line = {row["line"]: row for row in rows}
    result = []
    for index, turn in enumerate(turns):
        if turn["stage"] != "follow_up":
            continue
        line = turn["line"]
        row = by_line.get(line, {})
        kind = row.get("kind")
        basis = row.get("basis")
        if (counts[line] > 1 or (row.get("probe") and row["probe"] != turn["text"])
                or (row.get("opening") and row["opening"] != opening["text"])):
            continue
        premise = _archive_premise(opening["text"], turn["text"])
        if premise and any(premise in t["text"] for t in turns[:index]):
            premise = ""
        if not row or (kind == "original_requirement" and premise):
            basis = premise
            kind = "new_condition"
        if kind not in ("new_condition", "original_requirement") or not isinstance(basis, str):
            continue
        basis = basis.strip()
        if sum(c.isalnum() for c in basis) < 4:
            continue
        if kind == "original_requirement" and basis not in opening["text"]:
            continue
        if kind == "new_condition" and (basis not in turn["text"] or any(basis in t["text"] for t in turns[:index])):
            continue
        result.append({"line": line, "probe": turn["text"], "kind": kind, "basis": basis,
                       "opening_line": opening["line"], "opening": opening["text"]})
    return result


def probe_for_answer(scopes, turns, line):
    """Use only the probe immediately preceding this supplement, not a later probe."""
    previous = None
    for turn in turns:
        if turn["stage"] == "follow_up":
            previous = turn["line"]
        if turn["line"] == line:
            if turn["stage"] == "supplement":
                return next((s for s in verified_probe_scopes(scopes, turns) if s["line"] == previous), None)
            break
    return None


def scope_for_answer(scopes, turns, line):
    return (probe_for_answer(scopes, turns, line) or {}).get("kind", "")


def disputed_timing(claim, scopes):
    """Flag only a timing criticism that names a checked late-arriving condition."""
    for clause in re.split(r"[。？！；;\n]", str(claim or "")):
        if not re.search(r"(?:首答|初答|首次回答|第一次回答).{0,12}(?:遗漏|漏|缺|未|没有|没|应|须|要|补充|就说)"
                         r"|(?:需要|应该|应当|务必|放进|放到|补进).{0,6}(?:首答|初答|首次回答)"
                         r"|(?:追问|提醒|提示)(?:后|之后)?才", clause):
            continue
        if re.search(r"(?:无需|不必|不用|不应|不该|没有必要|无须)", clause):
            continue
        for scope in scopes:
            if scope["kind"] != "new_condition":
                continue
            # Require a content phrase specific to the cited premise, so a valid
            # criticism of another part of the opening is not accidentally hidden.
            terms = re.findall(r"[\w]+", scope["basis"])
            if any(word[i:i+3] in clause and word[i:i+3] not in scope["opening"]
                   for word in terms for i in range(len(word)-2)):
                return scope
    return None


def scope_correction(scope, turns):
    supplement = next((t for t in turns if t["line"] > scope["line"]), None)
    if not supplement or supplement["stage"] != "supplement":
        return None
    premise = scope["basis"]
    return {
        "status": "counterevidence",
        "source": {"line": supplement["line"], "role": "candidate", "stage": "supplement", "quote": supplement["text"]},
        "finding": "「%s」是面试官在第 %d 行追问时才给出的条件；应结合随后的补答判断候选人如何处理它。" % (premise, scope["line"]),
        "practice": "遇到「%s」时，你会保留原方案的哪一步，又会调整哪一步？" % premise,
        "success_criteria": ["指出新增条件怎样影响原先的判断，并解释依据。"],
    }

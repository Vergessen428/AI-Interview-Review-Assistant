"""Identify only explicitly imported practice material or exact older catalog copies."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from .applications import application_id
from .demo_interview import is_builtin_demo
from .question_evidence import transcript_turns


CASE_DIR = Path(__file__).resolve().parents[1] / "web" / "cases"
POSITION_FIELDS = ("company", "role", "team")
ROUND_FIELDS = ("round_name", "date")

# Exact transcripts shipped before the five practice interviews were expanded.
PREVIOUS_TRANSCRIPTS = {
    "a-growth-r1": "3b9f884d1b0c5b549ca0cef9c53ae91f42d5aeea694b5c5240008ffcb4aa40c2",
    "a-growth-r2": "69d8a3bdaafbd9b3805947c604b1d800a82eb34d5c582a62126d6dace6e4bf53",
    "a-growth-r3": "e5b951f9a8d9ce6b2db72ccfd109a37c5efb014ea13b3e6c820d46a605fc84d5",
    "a-commercial-r1": "dc154a4dca5065e6bd9ee1436cc1005238998c1f80b0f4696a4bff9584a980bd",
    "b-growth-r1": "f5c115a9e8c972ba60df6044a744e577f2dd22eb00e1b0e124e45765977c764c"
}


class PracticeCaseExists(ValueError):
    def __init__(self, interview_id):
        super().__init__("这份练习案例已经录入。当前草稿仍保留，可以从案例列表打开已录入档案。")
        self.interview_id = interview_id


@lru_cache(maxsize=1)
def practice_catalog():
    entries = json.loads((CASE_DIR / "catalog.json").read_text(encoding="utf-8"))
    general = json.loads((CASE_DIR / "general.json").read_text(encoding="utf-8"))
    entries.extend({**case, "coaching_mode": "general"} for case in general)
    return {case["id"]: {**case, "transcript": (CASE_DIR / (case["id"] + ".txt")).read_text(encoding="utf-8").strip()}
            for case in entries}


def practice_question_outline(transcript):
    """The authored catalog distinguishes every opening and every probe by its speaker label."""
    if not isinstance(transcript, str) or not any(transcript.strip() == c["transcript"] for c in practice_catalog().values()):
        return []
    turns = transcript_turns(transcript)
    return [{"line": opener["line"], "question": opener["text"], "answer_line": answer["line"],
             "first_answer": answer["text"]} for opener, answer in zip(turns, turns[1:])
            if opener["speaker"] == "面试官" and answer["role"] == "candidate"]


def _matches(case, source, fields):
    return all(case[field] == str(source.get(field) or "").strip() for field in fields)


def _is_case_round(case, record, team):
    if team != case["team"] or not _matches(case, record, ("company", "role", *ROUND_FIELDS)):
        return False
    if record.get("practice_case_id"):
        return record["practice_case_id"] == case["id"]
    text = str(record.get("transcript") or "").strip()
    return text == case["transcript"] or hashlib.sha256(text.encode("utf-8")).hexdigest() == PREVIOUS_TRANSCRIPTS.get(case["id"])


def case_source_fields(record, team):
    # Older manually imported synthetic archives explicitly labelled both their
    # employer and their JD, before the catalog had stable case IDs.
    declared = (str(record.get("company") or "").endswith("（合成示例）")
                and str(record.get("job_description") or "").strip().startswith("合成练习岗位。"))
    if record.get("practice_case_id"):
        return {"practice_case_id": record["practice_case_id"], "material_source": "practice"}
    for case in practice_catalog().values():
        if _is_case_round(case, record, team):
            return {"practice_case_id": case["id"], "material_source": "practice"}
    if declared or record.get("material_source") == "practice" or is_builtin_demo(record):
        return {"material_source": "practice"}
    return {}


def retain_legacy_case_source(original, updated, groups):
    """Pin an exact older copy only when an explicit edit keeps the same case round."""
    team = groups[application_id(original)].get("team", "")
    source = case_source_fields(original, team)
    if source:
        updated["material_source"] = "practice"
    if original.get("practice_case_id") or any(original.get(field) != updated.get(field)
                                               for field in ("company", "role", *ROUND_FIELDS)):
        return
    if groups[application_id(updated)].get("team", "") == team:
        updated.update(source)


def practice_application(payload, records, groups):
    """Within the store's write lock, validate this source and resolve a single target position."""
    case_id = payload["practice_case_id"]
    case = practice_catalog().get(case_id) if isinstance(case_id, str) else None
    if not case:
        raise ValueError("所选练习案例不存在，请从案例列表重新打开。")
    aid = payload.get("application_id")
    position = groups.get(aid) if aid else payload
    supplied_fields = [field for field in POSITION_FIELDS if field in payload]
    if (not position or not _matches(case, position, POSITION_FIELDS)
            or not _matches(case, payload, (*supplied_fields, *ROUND_FIELDS))):
        raise ValueError("案例的岗位、团队、日期或轮次已改变。请按个人面试保存，或重新选择练习案例。")
    for record in records:
        team = groups[application_id(record)].get("team", "")
        if _is_case_round(case, record, team):
            raise PracticeCaseExists(record["id"])
    if aid:
        return aid
    matches = [group["id"] for group in groups.values() if _matches(case, group, POSITION_FIELDS)]
    if len(matches) > 1:
        raise ValueError("有多个岗位申请与练习案例相符，请先选择本场所属的岗位申请。")
    return matches[0] if matches else None

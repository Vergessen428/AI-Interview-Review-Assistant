"""Application identities and the backwards-compatible interview archive format."""
from collections import Counter

from .demo_interview import DEMO_APPLICATION_ID, is_builtin_demo, preferred_demo
from .resume_store import MAX_RESUME_CHARS

FIELD_LIMITS = {
    "company": 120, "role": 120, "team": 120, "job_description": 12000,
    "resume_id": 80, "resume_name": 120, "resume_context": MAX_RESUME_CHARS,
}


def unpack_archive(value):
    """Legacy archives contain only rounds. New archives atomically store both levels."""
    if isinstance(value, list):
        rounds, applications = value, []
    elif isinstance(value, dict):
        rounds, applications = value.get("interviews"), value.get("applications")
    else:
        raise ValueError("面试档案结构无效。")
    for rows in (rounds, applications):
        if not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("id"), str)
                                                and row["id"] for row in rows):
            raise ValueError("岗位或面试备份缺少有效标识。")
        if len({row["id"] for row in rows}) != len(rows):
            raise ValueError("岗位或面试备份包含重复标识。")
    for row in rounds:
        aid = row.get("application_id")
        if aid is not None and not isinstance(aid, str):
            raise ValueError("面试的岗位标识无效。")
    return rounds, applications


def application_fields(payload, *, partial=False):
    return {key: str(payload.get(key) or "").strip()[:limit]
            for key, limit in FIELD_LIMITS.items() if not partial or key in payload}


def application_id(record):
    if record.get("application_id"):
        return record["application_id"]
    if is_builtin_demo(record):
        return DEMO_APPLICATION_ID
    return "legacy-" + record["id"]


def application_index(records, registered):
    """Unassigned legacy rounds remain individually addressable without rewriting disk."""
    groups = {app["id"]: {**application_fields(app), "id": app["id"], "legacy": False} for app in registered}
    counts = Counter()
    demo = preferred_demo(records)
    for row in records:
        aid = application_id(row)
        if aid not in groups:
            groups[aid] = {**application_fields(row), "team": row.get("application_team", ""),
                           "id": aid, "legacy": aid != DEMO_APPLICATION_ID}
        if row is demo or not is_builtin_demo(row):
            counts[aid] += 1
    for aid, group in groups.items():
        group["round_count"] = counts[aid]
    return groups

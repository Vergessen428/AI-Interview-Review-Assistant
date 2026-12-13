"""Small local data store for interview records.

Keeps the candidate's interview material in one local JSON file instead of a
database. Writes are atomic (temp file + os.replace) and guarded by a lock.
"""

import copy
import json
import os
import re
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .applications import application_fields, application_id, application_index, unpack_archive
from .coaching_evidence import audit_coaching, practice_view
from .data_retention import transcript_eligible
from .score_evidence import limit_sparse_score
from .demo_interview import (DEMO_APPLICATION_ID, SAMPLE_ASSESSMENT_FIELDS, has_legacy_sample_scores,
                             is_builtin_demo, preferred_demo)
from .interview_review import sample_review
from .review_identity import identify_review, action_signature, advice_signature, review_needs_evidence, stable_id
from .probe_scope import verified_probe_scopes
from .question_evidence import (
    candidate_quote, complete_block_questions, first_answer_source, has_explanation,
    mark_incomplete_assessment, needs_assessment_repair, question_exchanges, question_text,
    restore_diagnostic_sources, split_material,
)
from .question_revisit import revisit_snapshot, update_revisit
from .practice_feedback import attempt_feedback, conversion_exercise
from .growth_practice import GrowthPractice
from .local_store import StoreDataError, read_json_value
from .resume_store import MAX_RESUME_CHARS
from .coaching_mode import mode_preference, profile_for, refresh_general_quality, resolve_mode
from .practice_cases import (case_source_fields, practice_application, practice_catalog,
                             practice_question_outline, retain_legacy_case_source)
from .practice_replay import published_review
from .research_grounding import calculate_relevance


def _unique_matches(old, new, keys):
    """Match both directions uniquely before transferring user-entered history."""
    matches = {}
    used = set()
    for key in keys:
        old_keys = [key(item) for item in old]
        new_keys = [key(item) for item in new]
        old_counts, new_counts = Counter(old_keys), Counter(new_keys)
        indices = {value: i for i, value in enumerate(old_keys) if value and old_counts[value] == 1}
        for i, value in enumerate(new_keys):
            j = indices.get(value)
            if i not in matches and j is not None and j not in used and new_counts[value] == 1:
                matches[i] = old[j]
                used.add(j)
    return matches, [item for j, item in enumerate(old) if j not in used]


class InterviewEditConflict(ValueError):
    pass


class InterviewStore:
    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.growth_practice = GrowthPractice()
        os.makedirs(os.path.dirname(path), exist_ok=True)

    def list(self) -> List[Dict[str, Any]]:
        return self.workspace()["interviews"]

    def workspace(self) -> Dict[str, Any]:
        with self._lock:
            records, registered = self._read_bundle()
            self._prepare_records(records, registered)
            groups = application_index(records, registered)
            chosen = preferred_demo(records)
            summaries = []
            for record in sorted(records, key=lambda item: item.get("updated_at", ""), reverse=True):
                summary = self._summary(record)
                summary["application_team"] = groups[record["application_id"]].get("team", "")
                summary.update(case_source_fields(record, summary["application_team"]))
                summary["demo_duplicate"] = chosen is not None and record is not chosen and is_builtin_demo(record)
                summaries.append(summary)
            return {"interviews": summaries, "applications": list(groups.values()),
                    "question_revisit": revisit_snapshot(records, groups)}

    def change_revisit(self, payload):
        with self._lock:
            records, registered = self._read_bundle()
            self._prepare_records(records, registered)
            update_revisit(records, payload)
            self._write_all(records, registered)
            return revisit_snapshot(records, application_index(records, registered))

    def archive_snapshot(self):
        with self._lock:
            records, registered = self._read_bundle()
            self._prepare_records(records, registered)
            return {"interviews": records, "applications": registered}

    def save_application(self, payload, aid=None):
        with self._lock:
            records, registered = self._read_bundle()
            groups = application_index(records, registered)
            if aid is not None and aid not in groups:
                return None
            entry = application_fields(groups.get(aid, {}))
            entry.update(application_fields(payload, partial=True))
            if not entry.get("company") or not entry.get("role"):
                raise ValueError("请填写公司名称和岗位名称。")
            entry["id"] = aid or uuid.uuid4().hex
            registered = [app for app in registered if app["id"] != entry["id"]] + [entry]
            self._write_all(records, registered)
            return {**entry, "legacy": False, "round_count": groups.get(aid, {}).get("round_count", 0)}

    def delete_application(self, aid):
        with self._lock:
            records, registered = self._read_bundle()
            if any(application_id(record) == aid for record in records):
                raise ValueError("这个岗位仍有面试记录。请先将轮次移至其他岗位，或逐场删除。")
            kept = [entry for entry in registered if entry["id"] != aid]
            if len(kept) == len(registered):
                return False
            self._write_all(records, kept)
            return True

    def get(self, interview_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            records, registered = self._read_bundle()
            for record in self._prepare_records(records, registered):
                if record["id"] == interview_id:
                    team = application_index(records, registered)[record["application_id"]]["team"]
                    return {**copy.deepcopy(record), **case_source_fields(record, team),
                            "needs_review_evidence": review_needs_evidence(record)}
        return None

    def records(self) -> List[Dict[str, Any]]:
        """Return full records for local aggregate memory, never just sidebar summaries."""
        with self._lock:
            records, registered = self._read_bundle()
            self._prepare_records(records, registered)
            return self._records_with_sources(records, registered)

    @staticmethod
    def _records_with_sources(records, registered):
        groups = application_index(records, registered)
        return [{**record, **case_source_fields(record, groups[application_id(record)]["team"])} for record in records]

    def _new_record(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        now = self._now()
        record = self._normalise(payload)
        self._separate_notes(record)
        record["jd_profile"] = profile_for(record)
        record.update({"id": uuid.uuid4().hex, "created_at": now, "updated_at": now, "review": None})
        return record

    def _attach_initial_review(self, record, review):
        identify_review(review)
        for action in review.get("action_plan", []):
            self._bind_action_source(action, record)
        record["review"] = review
        self._refresh_question_evidence(record)
        audit_coaching(record)

    def seed_practice_archive(self, *, include_general=True):
        """Start a new showcase with a complete set, never reseed a user's saved or cleared archive."""
        with self._lock:
            if os.path.exists(self.path):
                return False
            positions, records = {}, []
            for key, case in practice_catalog().items():
                if not include_general and case.get("coaching_mode") == "general":
                    continue
                aid = stable_id("application", case["company"], case["role"], case["team"])
                positions.setdefault(aid, {**application_fields(case), "id": aid})
                record = self._new_record({**case, "status": "已面试"})
                record.update(id=key, application_id=aid, practice_case_id=key, material_source="practice")
                self._attach_initial_review(record, published_review(record))
                records.append(record)
            self._write_all(records, list(positions.values()))
            return True

    def load_demo(self, sample):
        with self._lock:
            records = self._read_all()
            record = preferred_demo(records)
            created = record is None
            if created:
                record = self._new_record(sample)
                record["application_id"] = DEMO_APPLICATION_ID
                records.append(record)
            elif record.get("review") or record.get("transcript_cleared"):
                return record, False
            # Some older sample loaders saved only the materials. Complete that exact
            # sample in place while keeping its interview ID and user-owned notes.
            self._attach_initial_review(record, copy.deepcopy(sample["review"]))
            self._write_all(records)
            return record, created

    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.create_with_status(payload)[0]

    def create_with_status(self, payload: Dict[str, Any]):
        with self._lock:
            records, registered = self._read_bundle()
            creation_id = payload.get("client_creation_id")
            if creation_id is not None:
                if not isinstance(creation_id, str) or not re.fullmatch(r"[a-f0-9]{32}", creation_id):
                    raise ValueError("录入草稿标识无效，请重新打开录入页。")
                existing = next((row for row in records if row.get("client_creation_id") == creation_id), None)
                if existing is not None:
                    return copy.deepcopy(existing), False
            aid = payload.get("application_id")
            if aid is not None and not isinstance(aid, str):
                raise ValueError("请选择有效的岗位申请。")
            groups = application_index(records, registered) if aid or "practice_case_id" in payload else {}
            if "practice_case_id" in payload:
                aid = practice_application(payload, records, groups)
            if aid:
                group = groups.get(aid)
                if group is None:
                    raise ValueError("所选岗位申请已不存在，请重新选择。")
                details = {**application_fields(group), **payload, "company": group["company"], "role": group["role"]}
                # A legacy application can outlive its founding round. Register its defaults
                # the first time it is explicitly used so its identity is preserved.
                if not any(app["id"] == aid for app in registered):
                    registered.append({**application_fields(group), "id": aid})
            else:
                details = payload
                aid = DEMO_APPLICATION_ID if is_builtin_demo(payload) else uuid.uuid4().hex
                if aid != DEMO_APPLICATION_ID:
                    registered.append({**application_fields(payload), "id": aid})
            record = self._new_record(details)
            record["application_id"] = aid
            if creation_id:
                record["client_creation_id"] = creation_id
            if "practice_case_id" in payload:
                record["practice_case_id"] = payload["practice_case_id"]
            if payload.get("include_practice_review") is True:
                # Validate first. Import material and review together or neither.
                self._attach_initial_review(record, published_review(record))
            records.append(record)
            self._write_all(records, registered)
        return copy.deepcopy(record), True

    def update(self, interview_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            records, registered = self._read_bundle()
            self._prepare_records(records, registered)
            for index, record in enumerate(records):
                if record["id"] != interview_id:
                    continue
                expected = payload.get("expected_fields")
                if expected is not None:
                    if not isinstance(expected, dict):
                        raise ValueError("编辑基准无效，请重新打开档案。")
                    for key in expected.keys() & payload.keys():
                        if record.get(key) != expected[key] and record.get(key) != payload[key]:
                            raise InterviewEditConflict("这场档案的同一项已在别处更新。当前草稿已保留，请打开最新档案核对。")
                merged = dict(record)
                merged.update(self._normalise(payload, partial=True))
                self._separate_notes(merged)
                aid = payload.get("application_id")
                if aid is not None and not isinstance(aid, str):
                    raise ValueError("请选择有效的岗位申请。")
                groups = application_index(records, registered)
                if aid and aid == record["application_id"]:
                    for field in ("company", "role"):
                        merged[field] = record.get(field, "")
                if aid and aid != record["application_id"]:
                    group = groups.get(aid)
                    if group is None:
                        raise ValueError("所选岗位申请已不存在，请重新选择。")
                    merged.update(application_id=aid, company=group["company"], role=group["role"])
                    if not any(app["id"] == aid for app in registered):
                        registered.append({**application_fields(group), "id": aid})
                if expected is not None and not (merged.get("company") and merged.get("role")):
                    raise ValueError("请填写公司和岗位。")
                retain_legacy_case_source(record, merged, groups)
                jd_changed = merged.get("job_description", "") != record.get("job_description", "")
                if jd_changed:
                    # Reuse analysis only if the caller supplied it for the new JD.
                    if merged.get("jd_analysis") == record.get("jd_analysis"):
                        merged["jd_analysis"] = None
                    if "jd_profile" not in payload:
                        merged["jd_profile"] = None
                role_changed = merged.get("role") != record.get("role")
                previous_mode = resolve_mode(record)
                if (merged.get("coaching_mode") != record.get("coaching_mode")
                        and isinstance(record.get("review"), dict)):
                    # Legacy reviews always used the product framework. Retain them on read,
                    # but respect an explicit switch even if today's auto choice is general.
                    previous_mode = record["review"].get("coaching_mode", "pm")
                mode_changed = resolve_mode(merged) != previous_mode
                if mode_changed or role_changed:
                    merged.pop("jd_profile", None)
                merged["jd_profile"] = profile_for(merged)
                merged["updated_at"] = self._now()
                records[index] = merged
                transcript_changed = merged.get("transcript") != record.get("transcript")
                if transcript_changed:
                    merged.pop("transcript_cleared", None)
                    merged.pop("transcript_cleared_at", None)
                    merged.pop("cleared_builtin_demo", None)
                date_changed = merged.get("date") != record.get("date")
                if (transcript_changed or jd_changed or date_changed or mode_changed or role_changed) and isinstance(merged.get("review"), dict):
                    merged["review_stale"] = True
                    self._refresh_question_evidence(merged)
                    audit_coaching(merged)
                    self._apply_validations(records, registered)
                self._write_all(records, registered)
                return copy.deepcopy(merged)
        return None

    def save_question_assessments(self, snapshot, corrections):
        """Merge only newly verified question assessments into the unchanged source review."""
        with self._lock:
            records = self._read_all()
            record = next((r for r in records if r["id"] == snapshot["id"]), None)
            if not record or record.get("review_stale") or any(record.get(k) != snapshot.get(k)
                    for k in ("transcript", "job_description", "review")):
                raise ValueError("校对期间档案已更新，请重新打开这场复盘。")
            review = record["review"]
            proposed = {q.get("question_id"): q for q in corrections.get("questions", []) if q.get("evidence_source")}
            questions = review.get("questions") or []
            changed = 0
            for question, exchange in zip(questions, question_exchanges(record["transcript"], questions)):
                item = proposed.get(question.get("question_id"))
                if (not item or not needs_assessment_repair(question) or not has_explanation(item.get("assessment"))
                        or not item.get("assessment_scored_by") or item.get("assessment_status") == "needs_explanation"):
                    continue
                source = item["evidence_source"]
                if not any(t["role"] == "candidate" and t["line"] == source["line"] and
                           source["quote"] in t["text"] for t in exchange):
                    continue
                for key in ("evidence", "evidence_source", "evidence_quality", "assessment", "score", "assessment_scored_by"):
                    question[key] = copy.deepcopy(item[key])
                if item.get("next_practice") and item.get("advice_id"):
                    question.update(next_practice=item["next_practice"], advice_id=item["advice_id"],
                                    practice_criterion=item.get("practice_criterion", ""))
                question.pop("assessment_status", None)
                changed += 1
            if changed:
                review.setdefault("review_quality", {})["answered_questions"] = sum(
                    bool(q.get("answer_summary") or q.get("evidence_quality") == "verified") for q in questions)
                refresh_general_quality(review)
                record["updated_at"] = self._now()
                self._write_all(records)
            return changed

    def save_review(self, interview_id: str, review: Dict[str, Any], expected_transcript: Optional[str] = None,
                    expected_jd: Optional[str] = None, expected_date: Optional[str] = None,
                    expected_role: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            records = self._read_all()
            for index, record in enumerate(records):
                if record["id"] != interview_id:
                    continue
                if expected_transcript is not None and record.get("transcript", "") != expected_transcript:
                    raise ValueError("生成期间转写已变更，请根据已保存的新转写重新复盘。")
                if expected_jd is not None and record.get("job_description", "") != expected_jd:
                    raise ValueError("生成期间岗位 JD 已变更，请根据已保存的新材料重新复盘。")
                if expected_date is not None and (record.get("date") or "") != expected_date:
                    raise ValueError("生成期间面试日期已变更，请按新日期重新复盘。")
                stored_review = copy.deepcopy(review) if isinstance(review, dict) else {}
                if ((expected_role is not None and expected_role != record.get("role", ""))
                        or ("coaching_mode" in stored_review and stored_review["coaching_mode"] != resolve_mode(record))):
                    raise ValueError("生成期间岗位或复盘方式已变更，请按新材料重新复盘。")
                previous_review = record.get("review") if isinstance(record.get("review"), dict) else {}
                identify_review(stored_review)
                archive = list(previous_review.get("unmatched_practice") or [])
                questions = stored_review.get("questions") or []
                old_questions = [q for q in previous_review.get("questions") or [] if isinstance(q, dict)]
                # Indistinguishable duplicate question titles cannot be rematched
                # by their display order after regeneration.
                matches, unmatched = _unique_matches(old_questions, questions, [lambda q: question_text(q.get("question"))])
                for i, question in enumerate(questions):
                    previous = matches.get(i)
                    question.pop("attempts", None)
                    if previous:
                        question["question_id"] = previous["question_id"]
                        if advice_signature(previous) == advice_signature(question):
                            question["advice_id"] = previous["advice_id"]
                        else:
                            question["advice_id"] = advice_signature(question)
                        question["attempts"] = copy.deepcopy(previous.get("attempts") or [])
                archive.extend(item for item in unmatched if item.get("attempts"))

                actions = stored_review.get("action_plan") or []
                old_actions = [a for a in previous_review.get("action_plan") or [] if isinstance(a, dict)]
                matches, unmatched = _unique_matches(old_actions, actions, [action_signature])
                reserved = {a.get("id") for a in [*old_actions, *archive] if isinstance(a, dict)}
                for i, action in enumerate(actions):
                    previous = matches.get(i)
                    action.pop("validation", None)
                    if previous is not None:
                        for field in ("id", "done", "completed_at", "acceptance_status", "acceptance_note", "attempts", "training_progress", "validation"):
                            if field in previous:
                                action[field] = copy.deepcopy(previous[field])
                    elif action["id"] in reserved:
                        # An outdated tab must not be able to post to a different exercise.
                        action["id"] = "action-" + uuid.uuid4().hex
                    self._bind_action_source(action, record)
                archive.extend(item for item in unmatched if item.get("attempts") or item.get("done")
                               or item.get("acceptance_note") or item.get("acceptance_status") in {"passed", "needs_retry"})
                identify_review(stored_review)
                if archive:
                    stored_review["unmatched_practice"] = archive
                record["review"] = stored_review
                record.pop("review_stale", None)
                record.pop("notes_separated", None)
                self._refresh_question_evidence(record)
                audit_coaching(record)
                record["updated_at"] = self._now()
                records[index] = record
                self._write_all(records)
                return copy.deepcopy(record)
        return None

    @staticmethod
    def _bind_action_source(action, record):
        action.setdefault("source_interview_id", record["id"])
        action.setdefault("source_interview_date", str(record.get("date", ""))[:20])
        action.setdefault("source_company", str(record.get("company", ""))[:120])
        action.setdefault("source_round_name", str(record.get("round_name", ""))[:80])
        action.setdefault("source_role", str(record.get("role", ""))[:120])

    def reconcile_validations(self, records: List[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Persist deterministic validation projections after review writes."""
        with self._lock:
            all_records, registered = self._read_bundle()
            if isinstance(records, list):
                all_records = copy.deepcopy(records)
                self._apply_validations(all_records, registered)
            else:
                self._prepare_records(all_records, registered)
            self._write_all(all_records, registered)
            return copy.deepcopy(all_records)

    def _apply_validations(self, records, registered):
        from .growth_memory import compute_validations

        validations = compute_validations(self._records_with_sources(records, registered))
        for record in records:
            if record.get("review_stale"):
                continue
            review = record.get("review") if isinstance(record.get("review"), dict) else {}
            actions = review.get("action_plan")
            for action in actions if isinstance(actions, list) else []:
                if not isinstance(action, dict):
                    continue
                key = (str(record.get("id", "")), str(action.get("id", "")))
                action["validation"] = copy.deepcopy(validations.get(key, self._pending_validation("尚无可计算的训练来源")))

    @staticmethod
    def _pending_validation(reason: str) -> Dict[str, Any]:
        return {"status": "pending", "interview_id": "", "source_skill_id": "", "delta": None, "evidence": "", "match_reason": reason[:240], "computed_at": ""}

    def delete(self, interview_id: str) -> bool:
        with self._lock:
            records = self._read_all()
            kept = [record for record in records if record.get("id") != interview_id]
            if len(kept) == len(records):
                return False
            self._write_all(kept)
            return True

    def replace_all(self, archive) -> None:
        records, registered = unpack_archive(archive)
        with self._lock:
            self._write_all(records, registered)

    def clear_transcripts(self, before: str = "") -> int:
        changed = 0
        with self._lock:
            records, registered = self._read_bundle()
            self._prepare_records(records, registered)
            groups = application_index(records, registered)
            for record in records:
                if not transcript_eligible(record, before):
                    continue
                # Older catalog imports are recognised by their original text.
                # Keep that provenance even when retention removes the text.
                record.update(case_source_fields(record, groups[application_id(record)]["team"]))
                if is_builtin_demo(record):
                    record["cleared_builtin_demo"] = True
                record["transcript"] = ""
                record["transcript_cleared"] = True
                record["transcript_cleared_at"] = self._now()
                review = record.get("review") if isinstance(record.get("review"), dict) else None
                if review is not None:
                    audit_coaching(record)
                    quality = review.setdefault("review_quality", {})
                    note = "原始转写已由用户清除，历史证据不应重新解释。"
                    quality["data_quality"] = (str(quality.get("data_quality", "")).strip() + " " + note).strip()[:1500]
                record["updated_at"] = self._now()
                changed += 1
            if changed:
                self._write_all(records, registered)
        return changed

    def set_action_done(
        self,
        interview_id: str,
        action_id: str,
        done: bool,
        acceptance_status: str = "",
        acceptance_note: str = "",
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            records = self._read_all()
            for index, record in enumerate(records):
                if record["id"] != interview_id:
                    continue
                review = record.get("review") or {}
                actions = review.get("action_plan") or []
                found = False
                for action in actions:
                    if action.get("id") == action_id:
                        if acceptance_status == "passed":
                            attempts = action.get("attempts") if isinstance(action.get("attempts"), list) else []
                            has_post_test = any(
                                isinstance(item, dict) and item.get("phase") == "post_test"
                                for item in attempts
                            )
                            if not has_post_test:
                                raise ValueError("完成后测训练记录后，才能将行动标记为已通过。")
                        action["done"] = bool(done)
                        action["completed_at"] = self._now() if done else ""
                        if acceptance_status in {"pending", "passed", "needs_retry"}:
                            action["acceptance_status"] = acceptance_status
                        elif not done:
                            action["acceptance_status"] = "pending"
                        if acceptance_note is not None:
                            action["acceptance_note"] = str(acceptance_note).strip()[:800]
                        found = True
                if not found:
                    return None
                record["review"] = review
                record["updated_at"] = self._now()
                records[index] = record
                self._write_all(records)
                return copy.deepcopy(record)
        return None

    def add_question_attempt(self, interview_id, question_id, advice_id, response, comparison=None, counts=None):
        response = str(response or "").strip()
        if (not response and counts is None) or len(response) > 4000:
            raise ValueError("请填写 1 到 4000 字的试答。")
        with self._lock:
            records = self._read_all()
            context = None
            if comparison is not None:
                context = self.growth_practice.resolve(comparison, interview_id, question_id, records)
            for record in records:
                if record.get("id") != interview_id:
                    continue
                for question in (record.get("review") or {}).get("questions") or []:
                    if question.get("question_id") != question_id:
                        continue
                    practice = question.get("coaching_practice") or {}
                    if context:
                        saved_advice = context
                    elif advice_id and advice_id == question.get("advice_id"):
                        saved_advice = {"advice_id": advice_id, "advice": question.get("next_practice", ""),
                                        "practice_criterion": question.get("practice_criterion", "")}
                    elif advice_id and advice_id == practice.get("advice_id"):
                        saved_advice = {"advice_id": advice_id, "advice": practice["practice"]}
                    else:
                        continue
                    feedback = attempt_feedback(question, saved_advice, record["review"].get("action_plan") or [], counts)
                    if not response:
                        response = f"算例作答：分子 {feedback['numerator']}，分母 {feedback['denominator']}。"
                    question.setdefault("attempts", []).append({
                        "id": uuid.uuid4().hex[:10], "response": response, "created_at": self._now(), "feedback": feedback,
                        "question_id": question_id, "question": question.get("question", ""), **saved_advice,
                    })
                    record["updated_at"] = self._now()
                    self._write_all(records)
                    return copy.deepcopy(record)
        return None

    def add_scenario_attempt(self, interview_id, action_id, payload):
        """Keep self-practice outside review/action scores and future model inputs."""
        def field(key, limit):
            value = payload.get(key)
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError("请核对练习题和回答，回答最多 4,000 字。")
            return value.strip()

        entry = {k: field(k, limit) for k, limit in (
            ("id", 64), ("scenario_id", 100), ("prompt", 1200), ("response", 4000))}
        entry["action_id"] = action_id
        with self._lock:
            records, registered = self._read_bundle()
            self._prepare_records(records, registered)
            record = next((r for r in records if r.get("id") == interview_id), None)
            if not record:
                return None
            actions = (record.get("review") or {}).get("action_plan") or []
            found = [practice_view(action) for action in actions if action.get("id") == action_id]
            if (len(found) != 1 or record.get("review_stale") or not record.get("transcript")
                    or found[0].get("action") != payload.get("expected_practice")):
                raise InterviewEditConflict("原练习已更新，请保留试答并重新打开这场复盘。")
            entry["practice"] = found[0]["action"]
            history = record.setdefault("scenario_attempts", [])
            prior = next((attempt for attempt in history if attempt.get("id") == entry["id"]), None)
            if prior is not None:
                if any(prior.get(k) != v for k, v in entry.items()):
                    raise InterviewEditConflict("这次试答已经保存，请重新打开练习。")
                return copy.deepcopy(history)
            history.append({**entry, "created_at": self._now()})
            self._write_all(records, registered)
            return copy.deepcopy(history)

    def add_action_attempt(
        self,
        interview_id: str,
        action_id: str,
        phase: str,
        response: str,
        score: Any = None,
        criteria_met: Any = None,
        note: str = "",
    ) -> Dict[str, Any]:
        """Append one deterministic pre-test/rewrite/post-test training step.

        The store owns phase ordering and bounds. A model may later explain the
        answer, but it cannot manufacture completion or bypass the sequence.
        """
        phase = str(phase or "").strip().lower()
        if phase not in {"pre_test", "rewrite", "post_test"}:
            raise ValueError("训练阶段必须是 pre_test、rewrite 或 post_test。")
        response = str(response or "").strip()
        if not response:
            raise ValueError("请先填写这一阶段的回答。")
        if len(response) > 4000:
            raise ValueError("训练回答不能超过 4000 字。")
        if score in (None, ""):
            bounded_score = None
        else:
            try:
                bounded_score = max(0, min(100, int(score)))
            except (TypeError, ValueError):
                raise ValueError("训练自评必须是 0 到 100 的整数。")
        if not isinstance(criteria_met, list):
            criteria_met = []
        criteria = [str(item).strip()[:240] for item in criteria_met if str(item).strip()][:4]
        note = str(note or "").strip()[:800]
        with self._lock:
            records = self._read_all()
            for index, record in enumerate(records):
                if record.get("id") != interview_id:
                    continue
                review = record.get("review") if isinstance(record.get("review"), dict) else {}
                actions = review.get("action_plan") if isinstance(review.get("action_plan"), list) else []
                for action in actions:
                    if action.get("id") != action_id:
                        continue
                    attempts = action.get("attempts") if isinstance(action.get("attempts"), list) else []
                    phases = {str(item.get("phase", "")) for item in attempts if isinstance(item, dict)}
                    if phase == "rewrite" and "pre_test" not in phases:
                        raise ValueError("请先记录前测，再提交重写。")
                    if phase == "post_test" and not {"pre_test", "rewrite"}.issubset(phases):
                        raise ValueError("请先完成前测和重写，再提交后测。")
                    attempt = {
                        "id": uuid.uuid4().hex[:10],
                        "phase": phase,
                        "response": response,
                        "self_score": bounded_score,
                        "criteria_met": criteria,
                        "note": note,
                        "created_at": self._now(),
                    }
                    attempts.append(attempt)
                    action["attempts"] = attempts[-12:]
                    action["training_progress"] = {
                        "pre_test": any(item.get("phase") == "pre_test" for item in action["attempts"] if isinstance(item, dict)),
                        "rewrite": any(item.get("phase") == "rewrite" for item in action["attempts"] if isinstance(item, dict)),
                        "post_test": any(item.get("phase") == "post_test" for item in action["attempts"] if isinstance(item, dict)),
                        "attempt_count": len(action["attempts"]),
                    }
                    record["review"] = review
                    record["updated_at"] = self._now()
                    records[index] = record
                    self._write_all(records)
                    return copy.deepcopy(record)
                return None
        return None

    @staticmethod
    def _refresh_question_evidence(record):
        review = record["review"]
        questions = [q for q in review.get("questions") or [] if isinstance(q, dict)]
        exchanges = question_exchanges(record.get("transcript"), questions)
        for question, exchange in zip(questions, exchanges):
            question["first_answer_source"] = None if record.get("review_stale") else first_answer_source(exchange)
            question.pop("practice_example", None)
            example = conversion_exercise(question, exchange)
            if example:
                question["practice_example"] = example
            question["follow_up_scope"] = [] if record.get("review_stale") else verified_probe_scopes(question.get("follow_up_scope"), exchange)
            mark_incomplete_assessment(question)
            if question.get("evidence_quality") == "verified":
                source = candidate_quote(question.get("evidence"), exchange)
                question["evidence_source"] = source
                if not source:
                    question["evidence_quality"] = "unverified"
            if question.get("evidence_quality") in {"unverified", "missing"}:
                question["score"] = None

    def _read_all(self) -> List[Dict[str, Any]]:
        records, registered = self._read_bundle()
        return self._prepare_records(records, registered)

    @staticmethod
    def _separate_notes(record):
        transcript, notes = split_material(record.get("transcript"))
        if notes is None:
            return
        record["transcript"] = transcript
        existing = str(record.get("personal_notes") or "")
        if notes and not (existing == notes or existing.endswith("\n\n" + notes)):
            record["personal_notes"] = "\n\n".join(filter(None, (existing, notes)))
        if isinstance(record.get("review"), dict):
            # The model may have used the notes anywhere in this review.
            # Preserve old answers and attempts but exclude the entire old
            # interpretation until the on-site material is reviewed again.
            record["review_stale"] = True
            record["notes_separated"] = True

    def _read_bundle(self):
        value = read_json_value(self.path, [], (list, dict), "面试")
        try:
            records, registered = unpack_archive(value)
            # Project legacy mixed records safely on read. No file write on GET.
            for record in records:
                if isinstance(record, dict):
                    self._separate_notes(record)
            return records, registered
        except ValueError as exc:
            raise StoreDataError("面试或岗位档案结构无效，请先恢复备份。") from exc

    def _prepare_records(self, records, registered):
        current_sample = None
        for record in records:
            if not isinstance(record, dict):
                continue
            record["application_id"] = application_id(record)
            review = record.get("review")
            if isinstance(review, dict):
                if has_legacy_sample_scores(record):
                    if current_sample is None:
                        current_sample = sample_review()
                    review.update({key: copy.deepcopy(current_sample[key]) for key in SAMPLE_ASSESSMENT_FIELDS})
                # The old UI submitted just one shared ID for these rows. Retain
                # the record exactly as written; a matching title on a later
                # rerun cannot reveal which row the user actually clicked.
                for field, id_field in (("action_plan", "id"), ("questions", "question_id")):
                    items = [item for item in review.get(field) or [] if isinstance(item, dict)]
                    ids = Counter(item.get(id_field) for item in items)
                    for item in items:
                        key = item.get(id_field)
                        if key and ids[key] > 1 and item.get("attempts"):
                            review.setdefault("unmatched_practice", []).append(copy.deepcopy(item))
                            item["attempts"] = []
                            for status in ("training_progress", "done", "completed_at", "acceptance_status", "acceptance_note"):
                                item.pop(status, None)
                if not record.get("review_stale") and isinstance(review.get("questions"), list):
                    questions = [q for q in review["questions"] if isinstance(q, dict)]
                    transcript = record.get("transcript")
                    review["questions"] = complete_block_questions(transcript, questions, practice_question_outline(transcript))
                identify_review(review)
                self._refresh_question_evidence(record)
                if not record.get("review_stale") and not record.get("transcript_cleared"):
                    refresh_general_quality(review)
                restore_diagnostic_sources(record)
                limit_sparse_score(review, historical=True)
                audit_coaching(record)
            record.setdefault("coaching_mode", "auto")
            record["jd_profile"] = profile_for(record)
        # Rebuild derived labels on read so restored archives and deletions use current evidence.
        self._apply_validations(records, registered)
        return records

    def _write_all(self, records: List[Dict[str, Any]], registered=None) -> None:
        if registered is None:
            _, registered = self._read_bundle()
        archive = {"interviews": records, "applications": registered} if registered else records
        temporary_path = self.path + ".tmp"
        with open(temporary_path, "w", encoding="utf-8") as handle:
            json.dump(archive, handle, ensure_ascii=False, indent=2)
        os.replace(temporary_path, self.path)

    def _normalise(self, payload: Dict[str, Any], partial: bool = False) -> Dict[str, Any]:
        fields = {
            "company": 120,
            "role": 120,
            "round_name": 80,
            "date": 20,
            "status": 40,
            "job_description": 12000,
            "resume_context": MAX_RESUME_CHARS,
            "resume_id": 80,
            "resume_name": 120,
            "transcript": 32000,
            "personal_notes": 40000,  # Includes old 32k transcript + 8k note archives.
            "note_rehearsal": 8000,
        }
        result: Dict[str, Any] = {}
        for field, limit in fields.items():
            if partial and field not in payload:
                continue
            value = str(payload.get(field, "")).strip()
            result[field] = value[:limit]
        if not partial or "coaching_mode" in payload:
            result["coaching_mode"] = mode_preference(payload.get("coaching_mode", "auto"))
        if not partial or "outcome" in payload:
            outcome = str(payload.get("outcome", "")).strip().lower()
            result["outcome"] = outcome if outcome in {"passed", "failed", "pending"} else ""
        if not partial or "outcome_source" in payload or "outcome" in payload:
            # Outcome feedback is opt-in. Legacy records remain readable, but
            # a new result must carry an explicit self-report source.
            source = str(payload.get("outcome_source", "")).strip().lower()
            result["outcome_source"] = "self_reported" if source == "self_reported" and result.get("outcome", "") else ""
        if "jd_analysis" in payload:
            result["jd_analysis"] = payload.get("jd_analysis") if isinstance(payload.get("jd_analysis"), dict) else None
        if "jd_profile" in payload:
            result["jd_profile"] = payload.get("jd_profile") if isinstance(payload.get("jd_profile"), dict) else None
        if "research_context" in payload:
            sources = payload.get("research_context")
            result["research_context"] = [
                self._research_snapshot(item)
                for item in sources[:8] if isinstance(item, dict)
            ] if isinstance(sources, list) else []
        if not partial:
            result.setdefault("status", "待复盘")
            result.setdefault("personal_notes", "")
            result.setdefault("outcome", "")
            result.setdefault("outcome_source", "")
        return result

    def _research_snapshot(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """Keep bounded research context without copying raw public excerpts.

        The snapshot is context for question generation and review prompts, not
        evidence. Preserve the provenance and question-lead metadata so a saved
        interview remains connected to its JD-driven research after reload.
        """
        snapshot = {
            key: str(item.get(key, ""))[:900]
            for key in (
                "title", "url", "canonical_url", "platform", "platform_id", "company", "role",
                "round_name", "topic", "summary", "search_query", "query_source", "source_kind",
                "provenance_status", "retrieved_at", "fetch_status", "status",
            )
        }
        snapshot["research_id"] = str(item.get("id", "") or item.get("research_id", ""))[:80]
        raw_screening = item.get("screening") if isinstance(item.get("screening"), dict) else {}
        breakdown = {}
        for key in ("company_match", "role_match", "round_match", "topic_match", "interview_specificity", "recency"):
            raw_value = (raw_screening.get("relevance_breakdown") or {}).get(key)
            if raw_value is None:
                breakdown[key] = None
                continue
            try:
                breakdown[key] = max(0, min(100, int(raw_value)))
            except (TypeError, ValueError):
                breakdown[key] = 0
        snapshot["screening"] = {
            "recommendation": str(raw_screening.get("recommendation", "needs_review"))[:30],
            "relevance": calculate_relevance(breakdown),
            "relevance_breakdown": breakdown,
            "relevance_method": str(raw_screening.get("relevance_method", "legacy_unknown"))[:40],
            "not_applicable_dimensions": [str(item)[:60] for item in raw_screening.get("not_applicable_dimensions", []) if str(item).strip()][:6],
            "match_reasons": [str(item)[:160] for item in raw_screening.get("match_reasons", []) if str(item).strip()][:5],
            "reason": str(raw_screening.get("reason", ""))[:300],
        }

        raw_assessment = item.get("assessment") if isinstance(item.get("assessment"), dict) else {}
        leads = []
        for lead in raw_assessment.get("question_leads", []) if isinstance(raw_assessment.get("question_leads"), list) else []:
            if not isinstance(lead, dict) or not str(lead.get("question", "")).strip():
                continue
            leads.append({
                "question": str(lead.get("question", ""))[:300],
                "topic": str(lead.get("topic", ""))[:120],
                # Do not copy excerpt text into an interview context snapshot.
                "evidence_status": str(lead.get("evidence_status", "unverified"))[:30],
            })
            if len(leads) >= 4:
                break
        try:
            assessment_confidence = max(0, min(100, int(raw_assessment.get("confidence", 0) or 0)))
        except (TypeError, ValueError):
            assessment_confidence = 0
        snapshot["assessment"] = {
            "recommendation": str(raw_assessment.get("recommendation", ""))[:30],
            "confidence": assessment_confidence,
            "summary": str(raw_assessment.get("summary", ""))[:500],
            "claims": [str(value)[:300] for value in raw_assessment.get("claims", []) if str(value).strip()][:4]
            if isinstance(raw_assessment.get("claims"), list) else [],
            "question_leads": leads,
            "concerns": [str(value)[:300] for value in raw_assessment.get("concerns", []) if str(value).strip()][:5]
            if isinstance(raw_assessment.get("concerns"), list) else [],
        }
        return snapshot

    def _summary(self, record: Dict[str, Any]) -> Dict[str, Any]:
        review = record.get("review") or {}
        actions = review.get("action_plan") or []
        # The home page can preview a real question without fetching entire transcripts.
        question = next((q.get("question") for q in review.get("questions") or []
                         if isinstance(q, dict) and q.get("question") and q.get("evidence_source")), "")
        return {
            "id": record["id"],
            "company": record.get("company", "未命名公司"),
            "role": record.get("role", "未命名岗位"),
            "round_name": record.get("round_name", "面试"),
            "date": record.get("date", ""),
            "status": record.get("status", "待复盘"),
            "outcome": record.get("outcome", ""),
            "application_id": application_id(record),
            "resume_id": record.get("resume_id", ""),
            "has_review": bool(record.get("review")),
            "review_stale": bool(record.get("review_stale")),
            "needs_review_evidence": review_needs_evidence(record),
            "coaching_mode": record.get("coaching_mode", "auto"),
            "notes_only": bool((record.get("personal_notes") or record.get("note_rehearsal")) and not record.get("transcript")),
            "preview_question": "" if record.get("review_stale") or record.get("transcript_cleared") else question,
            "action_count": len(actions),
            "open_actions": len([action for action in actions if not action.get("done")]),
            "resume_name": record.get("resume_name", ""),
            "updated_at": record.get("updated_at", ""),
        }

    def _now(self) -> str:
        return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

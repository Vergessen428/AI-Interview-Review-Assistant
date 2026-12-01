"""Small local data store for interview records.

Keeps the candidate's interview material in one local JSON file instead of a
database. Writes are atomic (temp file + os.replace) and guarded by a lock.
"""

import copy
import json
import os
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .demo_interview import is_builtin_demo, preferred_demo
from .review_identity import identify_review, action_signature
from .question_evidence import candidate_quote, question_exchanges, question_text
from .local_store import read_json_value
from .pm_skills import normalise_jd_profile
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


class InterviewStore:
    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(path), exist_ok=True)

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            records = self._read_all()
        chosen = preferred_demo(records)
        summaries = []
        for record in sorted(records, key=lambda item: item["updated_at"], reverse=True):
            summary = self._summary(record)
            summary["demo_duplicate"] = chosen is not None and record is not chosen and is_builtin_demo(record)
            summaries.append(summary)
        return summaries

    def get(self, interview_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for record in self._read_all():
                if record["id"] == interview_id:
                    return copy.deepcopy(record)
        return None

    def records(self) -> List[Dict[str, Any]]:
        """Return full records for local aggregate memory, never just sidebar summaries."""
        with self._lock:
            return copy.deepcopy(self._read_all())

    def _new_record(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        now = self._now()
        record = self._normalise(payload)
        record["jd_profile"] = normalise_jd_profile(record.get("job_description", ""), record.get("jd_analysis"), record.get("role", ""), record.get("jd_profile"))
        record.update({"id": uuid.uuid4().hex, "created_at": now, "updated_at": now, "review": None})
        return record

    def load_demo(self, sample):
        with self._lock:
            records = self._read_all()
            existing = preferred_demo(records)
            if existing is not None:
                return existing, False
            record = self._new_record(sample)
            record["review"] = copy.deepcopy(sample["review"])
            identify_review(record["review"])
            for action in record["review"].get("action_plan", []):
                self._bind_action_source(action, record)
            records.append(record)
            self._write_all(records)
            return record, True

    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        record = self._new_record(payload)
        with self._lock:
            records = self._read_all()
            records.append(record)
            self._write_all(records)
        return copy.deepcopy(record)

    def update(self, interview_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            records = self._read_all()
            for index, record in enumerate(records):
                if record["id"] != interview_id:
                    continue
                merged = dict(record)
                merged.update(self._normalise(payload, partial=True))
                merged["jd_profile"] = normalise_jd_profile(merged.get("job_description", ""), merged.get("jd_analysis"), merged.get("role", ""), merged.get("jd_profile"))
                merged["updated_at"] = self._now()
                records[index] = merged
                if merged.get("transcript") != record.get("transcript"):
                    merged.pop("transcript_cleared", None)
                    merged.pop("transcript_cleared_at", None)
                    if isinstance(merged.get("review"), dict):
                        merged["review_stale"] = True
                        self._refresh_question_evidence(merged)
                        self._apply_validations(records)
                self._write_all(records)
                return copy.deepcopy(merged)
        return None

    def save_review(self, interview_id: str, review: Dict[str, Any], expected_transcript: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            records = self._read_all()
            for index, record in enumerate(records):
                if record["id"] != interview_id:
                    continue
                if expected_transcript is not None and record.get("transcript", "") != expected_transcript:
                    raise ValueError("生成期间转写已变更，请根据已保存的新转写重新复盘。")
                stored_review = copy.deepcopy(review) if isinstance(review, dict) else {}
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
                        if previous.get("next_practice") == question.get("next_practice"):
                            question["advice_id"] = previous["advice_id"]
                        question["attempts"] = copy.deepcopy(previous.get("attempts") or [])
                archive.extend(item for item in unmatched if item.get("attempts"))

                actions = stored_review.get("action_plan") or []
                old_actions = [a for a in previous_review.get("action_plan") or [] if isinstance(a, dict)]
                matches, unmatched = _unique_matches(old_actions, actions, [
                    action_signature,
                    lambda a: a.get("action"),
                    lambda a: self._action_source_key(a) if a.get("source_gap_ids") else "",
                    lambda a: tuple(sorted(a.get("source_gap_ids") or [])),
                ])
                for i, action in enumerate(actions):
                    previous = matches.get(i)
                    action.pop("validation", None)
                    if previous is not None:
                        for field in ("id", "done", "completed_at", "acceptance_status", "acceptance_note", "attempts", "training_progress", "validation"):
                            if field in previous:
                                action[field] = copy.deepcopy(previous[field])
                    self._bind_action_source(action, record)
                archive.extend(item for item in unmatched if item.get("attempts") or item.get("done") or item.get("acceptance_note"))
                identify_review(stored_review)
                if archive:
                    stored_review["unmatched_practice"] = archive
                record["review"] = stored_review
                record.pop("review_stale", None)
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

    @staticmethod
    def _action_source_key(action: Dict[str, Any]) -> str:
        gaps = sorted({str(value).strip() for value in action.get("source_gap_ids", []) if str(value).strip()})
        skills = sorted({str(value).strip() for value in action.get("source_skill_ids", []) if str(value).strip()})
        if not gaps and not skills:
            return ""
        return "gaps=%s|skills=%s" % (",".join(gaps), ",".join(skills))

    def reconcile_validations(self, records: List[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Persist deterministic validation projections after review writes."""
        with self._lock:
            all_records = copy.deepcopy(records) if isinstance(records, list) else self._read_all()
            self._apply_validations(all_records)
            self._write_all(all_records)
            return copy.deepcopy(all_records)

    def _apply_validations(self, records):
        from .growth_memory import compute_validations

        validations = compute_validations(records)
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

    def replace_all(self, records: List[Dict[str, Any]]) -> None:
        if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
            raise ValueError("面试备份结构无效。")
        with self._lock:
            self._write_all(copy.deepcopy(records))

    def clear_transcripts(self, before: str = "") -> int:
        changed = 0
        with self._lock:
            records = self._read_all()
            for record in records:
                marker = str(record.get("date") or record.get("updated_at") or "")
                if before and marker and marker >= before:
                    continue
                if not str(record.get("transcript", "")):
                    continue
                record["transcript"] = ""
                record["transcript_cleared"] = True
                record["transcript_cleared_at"] = self._now()
                review = record.get("review") if isinstance(record.get("review"), dict) else None
                if review is not None:
                    quality = review.setdefault("review_quality", {})
                    note = "原始转写已由用户清除，历史证据不应重新解释。"
                    quality["data_quality"] = (str(quality.get("data_quality", "")).strip() + " " + note).strip()[:1500]
                record["updated_at"] = self._now()
                changed += 1
            if changed:
                self._write_all(records)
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

    def add_question_attempt(self, interview_id, question_id, advice_id, response):
        response = str(response or "").strip()
        if not response or len(response) > 4000:
            raise ValueError("请填写 1 到 4000 字的试答。")
        with self._lock:
            records = self._read_all()
            for record in records:
                if record.get("id") != interview_id:
                    continue
                for question in (record.get("review") or {}).get("questions") or []:
                    if question.get("question_id") != question_id or question.get("advice_id") != advice_id:
                        continue
                    question.setdefault("attempts", []).append({
                        "id": uuid.uuid4().hex[:10], "response": response, "created_at": self._now(),
                        "question_id": question_id, "advice_id": advice_id,
                        "advice": question.get("next_practice", ""),
                    })
                    record["updated_at"] = self._now()
                    self._write_all(records)
                    return copy.deepcopy(record)
        return None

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
            if question.get("evidence_quality") == "verified":
                source = candidate_quote(question.get("evidence"), exchange)
                question["evidence_source"] = source
                if not source:
                    question["evidence_quality"] = "unverified"

    def _read_all(self) -> List[Dict[str, Any]]:
        records = read_json_value(self.path, [], list, "面试")
        for record in records:
            if not isinstance(record, dict):
                continue
            review = record.get("review")
            if isinstance(review, dict):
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
                identify_review(review)
                self._refresh_question_evidence(record)
            record["jd_profile"] = normalise_jd_profile(
                record.get("job_description", ""),
                record.get("jd_analysis"),
                record.get("role", ""),
                record.get("jd_profile"),
            )
        # Rebuild derived labels on read so restored archives and deletions use current evidence.
        self._apply_validations(records)
        return records

    def _write_all(self, records: List[Dict[str, Any]]) -> None:
        temporary_path = self.path + ".tmp"
        with open(temporary_path, "w", encoding="utf-8") as handle:
            json.dump(records, handle, ensure_ascii=False, indent=2)
        os.replace(temporary_path, self.path)

    def _normalise(self, payload: Dict[str, Any], partial: bool = False) -> Dict[str, Any]:
        fields = {
            "company": 120,
            "role": 120,
            "round_name": 80,
            "date": 20,
            "status": 40,
            "job_description": 12000,
            "resume_context": 8000,
            "resume_id": 80,
            "resume_name": 120,
            "transcript": 32000,
            "personal_notes": 8000,
        }
        result: Dict[str, Any] = {}
        for field, limit in fields.items():
            if partial and field not in payload:
                continue
            value = str(payload.get(field, "")).strip()
            result[field] = value[:limit]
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
        return {
            "id": record["id"],
            "company": record.get("company", "未命名公司"),
            "role": record.get("role", "未命名岗位"),
            "round_name": record.get("round_name", "面试"),
            "date": record.get("date", ""),
            "status": record.get("status", "待复盘"),
            "outcome": record.get("outcome", ""),
            "has_review": bool(record.get("review")),
            "review_stale": bool(record.get("review_stale")),
            "action_count": len(actions),
            "open_actions": len([action for action in actions if not action.get("done")]),
            "resume_name": record.get("resume_name", ""),
            "updated_at": record.get("updated_at", ""),
        }

    def _now(self) -> str:
        return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

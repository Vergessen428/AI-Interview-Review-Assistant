"""Bind a report's suggested practice to its original question and two current sources."""

import hmac
import secrets

from .growth_memory import report_source_version
from .review_identity import stable_id


class GrowthPracticeChanged(ValueError):
    pass


class GrowthPractice:
    def __init__(self):
        # Reports are transient. A restart requires generating a fresh report,
        # while previously saved practice history has no dependency on this key.
        self.key = secrets.token_bytes(32)

    def _signature(self, target, advice, refs, records):
        version = report_source_version(records, {})
        advice_id = stable_id("comparison", target, advice, refs, version)
        return advice_id, hmac.digest(self.key, advice_id.encode(), "sha256").hex()

    def attach(self, report, records):
        by_id = {r["id"]: r for r in records}
        for item in report.get("answer_comparisons", []):
            sources = item["sources"]
            refs = [{key: s[key] for key in ("interview_id", "question_id", "cited_line")} for s in sources]
            pair = [by_id[s["interview_id"]] for s in refs]
            for source in (sources[-1:] if item["chronological"] else sources):
                target = [source["interview_id"], source["question_id"]]
                _, signature = self._signature(target, item["next_step"], refs, pair)
                source["practice_signature"] = signature

    def resolve(self, payload, interview_id, question_id, records):
        message = "本次比较或来源已更新，请重新生成成长报告后再保存。"
        if not isinstance(payload, dict):
            raise GrowthPracticeChanged(message)
        refs, advice, signature = (payload.get(k) for k in ("sources", "advice", "signature"))
        if (not isinstance(refs, list) or len(refs) != 2 or not isinstance(advice, str)
                or not isinstance(signature, str) or len(signature) != 64 or not signature.isascii()):
            raise GrowthPracticeChanged(message)
        pair = []
        addresses = []
        by_id = {r["id"]: r for r in records}
        for ref in refs:
            if (not isinstance(ref, dict) or not isinstance(ref.get("interview_id"), str)
                    or not isinstance(ref.get("question_id"), str) or type(ref.get("cited_line")) is not int):
                raise GrowthPracticeChanged(message)
            row = by_id.get(ref["interview_id"])
            if row is None:
                raise GrowthPracticeChanged(message)
            pair.append(row)
            addresses.append({k: ref[k] for k in ("interview_id", "question_id", "cited_line")})
        advice_id, expected = self._signature([interview_id, question_id], advice, addresses, pair)
        if not hmac.compare_digest(signature, expected):
            raise GrowthPracticeChanged(message)
        sources = [{**ref, **{k: row.get(k, "") for k in ("date", "company", "role", "round_name")}}
                   for ref, row in zip(addresses, pair)]
        return {"advice_id": advice_id, "advice": advice, "practice_source": "growth_comparison", "sources": sources}

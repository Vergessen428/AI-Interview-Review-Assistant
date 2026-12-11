"""The workbench must judge a first answer using the question asked at the time."""
import json
import unittest
from unittest.mock import Mock, patch

import test_api_contract as api
from core.interview_review import _normalise_growth_report, _normalise_review

SHORT = "报名转化率具体怎么算？"
CONDITION = "没有收到提醒的人"
FULL = "报名转化率具体怎么算？请同时说明没有收到提醒的人是否纳入分母。"
FIRST = "同一组七天内报名的去重用户数除以进入活动页的去重用户数。"
PROBE = "没有收到提醒的人也进分母吗？"
LATER = "我会统计分组时的全部用户，关闭通知的人也留在原组。"
WRONG = "首答遗漏了没有收到提醒的人如何计入分母。"


def material(opening):
    return f"面试官：{opening}\n候选人：{FIRST}\n面试官追问：{PROBE}\n候选人：{LATER}"


def assessed(opening, kind):
    return {"question": opening, "follow_up_scope": [{"line": 3, "kind": kind, "basis": CONDITION}],
            "assessment": WRONG, "evidence": FIRST, "score": 2, "next_practice": "在首答中补充没有收到提醒的人如何计入。",
            "practice_criterion": "说清分母使用的人群。"}


class ScopeRoutes(unittest.TestCase):
    def setUp(self):
        self.contract = api.ApiContractTests()
        self.contract.setUp()
        self.addCleanup(self.contract.tearDown)
        self.request = self.contract.request

    def generate(self, opening, kind, day):
        code, data = self.request("POST", "/api/interviews", {
            "date": "2026-01-0" + str(day), "company": "合成练习", "role": "PM", "transcript": material(opening)})
        self.assertEqual(code, 201)
        iid = data["interview"]["id"]
        model = Mock()
        model.complete.return_value = json.dumps({"questions": [assessed(opening, kind)]})
        with patch.object(api.web_app, "build_model", return_value=model):
            code, data = self.request("POST", f"/api/interviews/{iid}/review", {})
        self.assertEqual(code, 200, data)
        self.assertIn("new_condition", model.complete.call_args.args[0])
        q, = self.request("GET", f"/api/interviews/{iid}")[1]["interview"]["review"]["questions"]
        scope, = q["follow_up_scope"]
        self.assertEqual((scope["kind"], scope["opening"], scope["opening_line"], scope["probe"], scope["line"]),
                         (kind, opening, 1, PROBE, 3))
        return iid, q

    def test_same_answers_different_original_request(self):
        older, q = self.generate(SHORT, "new_condition", 1)
        self.assertEqual(q["scope_feedback"]["line"], 3)
        self.assertIn(CONDITION, q["scope_feedback"]["assessment"])
        self.assertNotEqual(q["coaching_practice"]["practice"], q["next_practice"])
        current, q = self.generate(FULL, "original_requirement", 2)
        self.assertNotIn("scope_feedback", q)
        self.assertNotIn("coaching_practice", q)
        self.assertEqual(q["assessment"], WRONG)
        self.assertEqual(q["practice_criterion"], "说清分母使用的人群。")
        model = Mock()
        def report(prompt):
            records = json.loads(prompt.split("Reviewed interview records:\n")[1])
            exchanges = [r["question_exchanges"][0] for r in records]
            self.assertEqual([e["interview_id"] for e in exchanges], [older, current])
            return json.dumps({"answer_comparisons": [{"title": "首答漏答",
                "before": {"source_id": exchanges[0]["source_id"], "line": 4},
                "after": {"source_id": exchanges[1]["source_id"], "line": 4},
                "interpretation": "两次都要提示才说出。", "next_step": "首答就说明。"}]})
        model.complete.side_effect = report
        with patch.object(api.web_app, "build_model", return_value=model):
            code, data = self.request("POST", "/api/growth-report", {})
        self.assertEqual(code, 200, data)
        self.assertEqual(data["report"]["answer_comparisons"], [])

    def test_malformed_scope_cannot_relabel_a_follow_up(self):
        for opening, kind, line, basis in (
            (FULL, "new_condition", 3, CONDITION), (SHORT, "original_requirement", 3, CONDITION),
            (SHORT, "new_condition", 4, CONDITION), (SHORT, "new_condition", 3, "并未出现的条件"),
        ):
            q = assessed(opening, kind)
            q["follow_up_scope"][0].update(line=line, basis=basis)
            reviewed = _normalise_review({"questions": [q]}, transcript=material(opening))["questions"][0]
            self.assertEqual(reviewed["follow_up_scope"], [])
            self.assertNotIn("scope_feedback", reviewed)

    def test_same_new_constraint_can_be_compared_on_substance(self):
        from core.growth_comparison import answer_comparisons, report_exchanges
        records = [report_exchanges({"id": str(i), "date": f"2026-01-0{i}",
                    "transcript": material(SHORT), "review": {"questions": [assessed(SHORT, "new_condition")]}})[0]
                   for i in (1, 2)]
        sources = {r["source_id"]: r for r in records}
        a, b = records
        item = {"before": {"source_id": a["source_id"], "line": 4}, "after": {"source_id": b["source_id"], "line": 4},
                "title": "两次处理未送达", "interpretation": "两次都保留最初分组的人。", "next_step": "解释按送达人群比较的偏差。"}
        self.assertEqual(len(answer_comparisons([item], sources)), 1)
        self.assertEqual(answer_comparisons([{**item, "next_step": "在首答就处理通知未送达的用户。"}], sources), [])

    def test_older_records_recover_only_explicit_introductions(self):
        from core.practice_cases import practice_catalog
        from core.question_evidence import question_exchanges, transcript_turns
        from core.probe_scope import verified_probe_scopes
        transcript = practice_catalog()["a-growth-r3"]["transcript"]
        qs = [{"question": t["text"]} for t in transcript_turns(transcript) if t["speaker"] == "面试官"]
        exchange = question_exchanges(transcript, qs)[0]
        scope, = verified_probe_scopes(None, exchange)
        self.assertEqual((scope["opening_line"], scope["line"], scope["kind"]), (3, 5, "new_condition"))
        ambiguous = material(SHORT).replace(PROBE, "请再解释一下。")
        self.assertEqual(verified_probe_scopes(None, question_exchanges(ambiguous, [{"question": SHORT}])[0]), [])

    def test_report_suppresses_only_a_later_demonstrated_target(self):
        def change(status, day):
            source = {"interview_id": "third", "date": f"2026-01-0{day}", "line": 4, "evidence": LATER}
            return {"target_key": "specific", "action_target_keys": ["specific"], "gap_key": "definition",
                    "before": {**source, "interview_id": "first"}, "after": source, "status": status}
        actions = [{"action": "练习" + key, "target_key": key, "source_gap_ids": ["definition"]}
                   for key in ("specific", "different")]
        memory = {"interview_changes": {"third": [change("first_answer", 3)]}, "open_actions": actions}
        def priorities():
            return {a["action"] for a in _normalise_growth_report({}, memory)["priority_training"]}
        self.assertEqual(priorities(), {"练习different"})
        memory["interview_changes"]["fourth"] = [change("unverified", 4)]
        self.assertEqual(priorities(), {"练习different"})
        memory["interview_changes"]["fourth"] = [change("recurring", 4)]
        self.assertEqual(priorities(), {"练习specific", "练习different"})

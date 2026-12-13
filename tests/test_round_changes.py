"""Drive the review and memory endpoints using the same dated, uploaded case inputs."""
import json
import unittest
from unittest.mock import patch

import test_api_contract as api
from core.practice_cases import practice_catalog
from core.question_evidence import transcript_turns


class RoundChangesTests(unittest.TestCase):
    def setUp(self):
        self.api = api.ApiContractTests()
        self.api.setUp()
        self.addCleanup(self.api.tearDown)
        self.cases = practice_catalog()
        self.personal = False

    def upload(self, name, material=None, gap=False, date=None, other=None):
        case = self.cases[name]
        raw = case["transcript"] if material is None else material
        payload = {**case, "transcript": raw, "date": date or case["date"]}
        if self.personal:
            payload["company"] = "跨公司测试"
        code, data = self.api.request("POST", "/api/interviews", payload)
        self.assertEqual(code, 201, data)
        iid = data["interview"]["id"]
        turns = transcript_turns(raw)
        questions = [{"question": q["text"], "evidence": a["text"], "assessment": "回答中说明了自己的计算方式。"}
                     for q, a in zip(turns, turns[1:]) if q["speaker"] == "面试官" and a["role"] == "candidate"]
        model_output = {"questions": questions, "gaps": []}
        if gap:
            model_output["gaps"] = [{"canonical_gap_id": "metrics_experiment__definition", "title": "指标分母",
                                     "evidence": "我用报名人数除以页面访问次数。"}]
        if isinstance(other, dict):
            model_output.update(other)
        class Model:
            def complete(self, prompt):
                generated = other(prompt) if callable(other) else {}
                return json.dumps({**model_output, **generated}, ensure_ascii=False)
        with patch.object(api.web_app, "build_model", return_value=Model()):
            code, data = self.api.request("POST", f"/api/interviews/{iid}/review", {})
        self.assertEqual(code, 200, data)
        return iid

    def snapshot(self, scope=None):
        scope = scope or ("personal" if self.personal else "practice")
        code, data = self.api.request("GET", "/api/growth-memory?scope=" + scope)
        self.assertEqual(code, 200)
        return data["memory"]["interview_changes"]

    def test_cases_compare_original_answers_and_leave_unasked_open(self):
        one = self.upload("a-growth-r1", gap=True)
        two = self.upload("a-growth-r2")
        baseline = self.snapshot()
        self.assertNotIn(one, baseline)
        statuses = {(r["before"]["line"], r["after"]["line"]): r["status"] for r in baseline[two]}
        self.assertEqual(statuses[(4, 2)], "first_answer")
        self.assertEqual(statuses[(6, 6)], "recurring")
        third = self.upload("a-growth-r3")
        changes = self.snapshot()
        self.assertEqual(baseline[two], changes[two])
        item = next(x for x in changes[third] if x["target_key"] == "user-conversion:报名")
        self.assertEqual((item["before"]["interview_id"], item["after"]["line"], item["status"]), (two, 4, "first_answer"))
        self.assertEqual([s["interview_id"] for s in item["past_sources"]], [one, two])
        self.assertEqual([t["stage"] for t in item["after"]["turns"]], ["question", "first_answer", "follow_up", "supplement"])
        self.assertIn("关了通知", item["after"]["turns"][2]["text"])
        fourth = self.upload("a-commercial-r1")
        latest = next(x for x in self.snapshot()[fourth] if x["target_key"] == item["target_key"])
        self.assertEqual((latest["before"]["interview_id"], latest["status"], latest["after"], latest["prior_status"]),
                         (third, "unverified", None, "first_answer"))
        with patch.object(api.web_app, "build_model") as provider:
            provider.return_value.complete.return_value = "{}"
            status, payload = self.api.request("POST", "/api/growth-report", {"scope": "practice"})
        self.assertEqual(status, 200, payload)
        pattern = next(p for p in payload["report"]["recurring_patterns"] if p["skill"] == "metrics_experiment__definition")
        self.assertEqual(pattern["latest_observation"]["source"]["interview_id"], third)
        self.assertEqual(pattern["latest_observation"]["source"]["stage"], "first_answer")

    def test_corrected_formula_is_prompted_not_an_unresolved_repeat(self):
        self.personal = True
        self.upload("a-growth-r1", gap=True)
        text = self.cases["a-growth-r2"]["transcript"].replace(
            "总浏览量。", "总浏览量。\n面试官追问：一个人反复访问呢？\n"
            "候选人：我用七天内成功报名的去重用户数，除以打开活动页的去重用户数。")
        second = self.upload("a-growth-r2", text)
        _, response = self.api.request("GET", "/api/growth-memory?scope=personal")
        memory = response["memory"]
        item = next(x for x in memory["interview_changes"][second] if x["target_key"] == "user-conversion:报名")
        self.assertEqual((item["status"], item["after"]["line"]), ("prompted", 8))
        gap = next(x for x in memory["recurring_gaps"] if x["gap_key"] == "metrics_experiment__definition")
        self.assertEqual((gap["status"], gap["interview_count"]), ("single", 1))

    def test_same_case_prompted_absent_and_ambiguous(self):
        self.personal = True
        self.upload("a-growth-r1", gap=True)
        two = self.upload("a-growth-r2")
        q = "面试官：报名转化率具体怎么算？\n"
        proper = "我用七天内成功报名的去重用户数，除以打开活动页的去重用户数。"
        prompted = self.upload("a-growth-r3", q + "候选人：我看总报名数。\n面试官追问：请具体解释分母。\n候选人：" + proper)
        unasked = self.upload("a-growth-r3", "面试官：你怎么和运营协作？\n候选人：我拉运营核对试点名单。", date="2026-11-16")
        negated = self.upload("a-growth-r3", q + "候选人：有人说：" + proper + "我觉得这个说法不对。", date="2026-11-17")
        data = self.snapshot()
        items = [next(x for x in data[i] if x["target_key"] == "user-conversion:报名") for i in [prompted, unasked, negated]]
        self.assertEqual((items[0]["status"], items[0]["after"]["stage"], items[0]["after"]["line"],
                          items[0]["before"]["interview_id"]), ("prompted", "supplement", 4, two))
        self.assertTrue(all(x["status"] == "unverified" for x in items[1:]))
        self.assertIsNone(items[1]["after"])
        self.assertIn("有人说", items[2]["after"]["evidence"])
        self.assertEqual(items[-1]["before"]["interview_id"], prompted)

    def test_model_check_on_reworded_question_and_new_probe_boundary(self):
        self.personal = True
        opening, answer = "怎么检验活动带来的增量？", "我比较了上线前后的报名量。"
        first = self.upload("a-growth-r1", f"面试官：{opening}\n候选人：{answer}", other={
            "action_plan": [{"action": "说明如何留出同期对照组", "source_question": opening, "evidence": answer,
                             "success_criteria": ["说明两组如何分配"], "source_gap_ids": ["metrics_experiment__attribution"]}]})
        later = "这个新策略值得扩大吗？"
        correct = "我会先随机留出同期对照组。"

        def checks(prompt):
            mem = json.loads(prompt.rsplit("evidence for this interview):\n", 1)[1])
            target, = [t for t in mem["action_targets"] if t["interview_id"] == first]
            return {"action_checks": [{"target_key": target["target_key"], "evidence": correct, "question": later,
                                       "reason": "给出了可比的同期对照组。", "result": "demonstrated"}]}

        two = self.upload("a-growth-r2", f"面试官：{later}\n候选人：{correct}", other=checks)
        third = self.upload("a-growth-r3", f"面试官：{later}\n候选人：我需要先了解用户的成本。"
                            f"\n面试官追问：现在新增一个条件：允许随机分流一批用户。你怎么做？\n候选人：{correct}", other=checks)
        changes = self.snapshot()
        check, = [c for c in changes[two] if c["action_target_keys"]]
        self.assertEqual((check["status"], check["before"]["interview_id"], check["after"]["question"]),
                         ("first_answer", first, later))
        last = next(c for c in changes[third] if c["target_key"] == check["target_key"])
        self.assertEqual((last["status"], last["prior_status"], last["before"]["interview_id"]), ("unverified", "first_answer", two))

    def test_demonstrated_and_personal_rounds_stay_separate(self):
        self.upload("a-growth-r1", gap=True)
        two = self.upload("a-growth-r2")
        self.personal = True
        third = self.upload("a-growth-r3")
        self.assertNotIn(two, self.snapshot())
        self.assertNotIn(third, self.snapshot())
        practice = self.snapshot("practice")
        self.assertIn(two, practice)
        self.assertNotIn(third, practice)

    def test_same_day_and_user_ignored_gap(self):
        self.personal = True
        one = self.upload("a-growth-r1", gap=True)
        two = self.upload("a-growth-r2", date=self.cases["a-growth-r1"]["date"])
        third = self.upload("a-growth-r3")
        changes = self.snapshot()
        self.assertFalse(any(x["target_key"] == "user-conversion:报名" for i in [one, two, third] for x in changes.get(i, [])))
        self.api.overrides.upsert("metrics_experiment__definition", ignored=True)
        self.assertFalse(any(x["gap_key"] == "metrics_experiment__definition" for rows in self.snapshot().values() for x in rows))


if __name__ == "__main__":
    unittest.main()

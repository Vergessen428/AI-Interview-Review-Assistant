"""A verbatim quote alone must not retire the wrong exercise."""
import json
import unittest
from unittest.mock import patch

import test_api_contract as api
from core.action_validation import historical_action_targets, normalise_action_checks
from core.conversion_formula import formula_observation
from core.interview_review import _normalise_review
from core.question_evidence import question_exchanges


ACTION = "给出同期对照组与分组方式"
CRITERIA = ["说明两组如何分配"]
OPENING = "怎么检验活动带来的增量？"
ANSWER = "我会随机分组，留一组同期不发提醒，再比较两组报名率。"
SUPPLIED = "如果已经随机分组，留一组同期不发提醒，你怎么比较两组报名率？"
FORMULA = "我用七天内成功报名的去重用户数，除以打开活动页的去重用户数。"


def observation(opening, answer, *, quote=None, target=ACTION, criteria=CRITERIA, result="demonstrated"):
    transcript = f"面试官：{opening}\n候选人：{answer}"
    target = {"action": target, "success_criteria": criteria, "target_key": "checked-target"}
    row = {"target_key": "checked-target", "question": opening, "result": result,
           "evidence": quote or answer, "reason": "已经给出目标中的方法。"}
    return normalise_action_checks([row], [target], transcript, {"questions": [{"question": opening}]})


class ActionEvidenceTests(unittest.TestCase):
    def test_control_design_needs_evidence_from_the_cited_answer(self):
        self.assertFalse(observation("你怎么和运营协作？", "我拉运营核对试点名单。"))
        self.assertFalse(observation("你怎么和运营协作？", "我把运营和销售分成两组，各自核对试点名单。"))
        self.assertFalse(observation(OPENING, "我没有随机分组。", quote="随机分组"))
        partial, = observation(OPENING, "我会对比实验组和对照组的报名率。")
        self.assertEqual(partial["result"], "partial")
        self.assertIn("分配", partial["reason"])
        self.assertEqual(observation(OPENING, ANSWER, result="partial")[0]["result"], "partial")

    def test_first_answer_is_not_always_uncued(self):
        check, = observation(SUPPLIED, ANSWER)
        self.assertEqual(check["result"], "partial")
        self.assertIn("原问已提供", check["reason"])
        self.assertEqual(check["source"]["stage"], "first_answer")
        # A request for a method isn't itself a method.
        for question in ("如何把用户分成两组？", "新策略要不要扩到更多城市？"):
            self.assertEqual(observation(question, ANSWER)[0]["result"], "demonstrated")

    def test_goal_scope_does_not_spread_to_other_tasks(self):
        metric, = observation(SUPPLIED, FORMULA, target="说明对照组的报名率分母", criteria=["按用户去重"])
        self.assertEqual(metric["result"], "demonstrated")
        own, = observation("如何解决研发冲突？", "我拉研发一起调整开发排期。",
                           target="说清楚跨团队协调的方法", criteria=[])
        self.assertEqual(own["result"], "demonstrated")

    def test_a_quoted_equation_cannot_overrule_a_contradictory_worked_example(self):
        opening = "报名转化率具体怎么算？"
        for tail in ("同一个人访问三次，分母就算三次。", "同一用户看了3次，分母里记3次。",
                     "分母还是用页面浏览量。", "我最后选总浏览量作为分母。", "分母不去重。"):
            with self.subTest(tail=tail):
                text = f"面试官：{opening}\n候选人：{FORMULA}{tail}"
                turns, = question_exchanges(text, [{"question": opening}])
                self.assertIsNone(formula_observation("报名", turns))
                self.assertFalse(observation(opening, FORMULA + tail, quote=FORMULA,
                                             target="按用户计算报名转化率", criteria=["分母去重"]))
        for tail in ("同一个人访问三次，分母也只算一次。", "我不会把访问次数作为分母。"):
            text = f"面试官：{opening}\n候选人：{FORMULA}{tail}"
            turns, = question_exchanges(text, [{"question": opening}])
            self.assertEqual(formula_observation("报名", turns)[0], "first_answer")

    def test_stored_model_checks_replay_through_memory_and_growth_report(self):
        contract = api.ApiContractTests()
        contract.setUp()
        self.addCleanup(contract.tearDown)

        def round_record(day, question, answer, actions):
            transcript = f"面试官：{question}\n候选人：{answer}"
            row = contract.interviews.create({"company": "测试", "role": "产品经理", "date": day, "transcript": transcript})
            row["review"] = _normalise_review({"questions": [{"question": question, "evidence": answer}],
                                               "action_plan": actions}, transcript=transcript)
            return row

        original = "我比较了上线前后的报名量。"
        before = round_record("2026-01-01", OPENING, original, [
            {"action": ACTION, "source_question": OPENING, "evidence": original, "success_criteria": CRITERIA}])
        target, = historical_action_targets([before])
        for opening, answer, validation, change in (
            ("你怎么和运营协作？", "我拉运营核对试点名单。", "pending", "unverified"),
            (SUPPLIED, ANSWER, "inconclusive", "partial"),
            (OPENING, ANSWER, "supported", "first_answer"),
        ):
            with self.subTest(opening=opening):
                after = round_record("2026-01-02", opening, answer, [])
                after["review"]["action_checks"] = [{
                    "target_key": target["target_key"], "question": opening, "result": "demonstrated",
                    "evidence": answer, "source": {"line": 2}, "reason": "模型声称首答已给出对照方法。",
                }]
                contract.interviews.replace_all([before, after])
                with patch.object(api.web_app, "build_model") as provider:
                    provider.return_value.complete.return_value = json.dumps({})
                    status, response = contract.request("POST", "/api/growth-report", {})
                self.assertEqual(status, 200, response)
                memory, report = response["memory"], response["report"]
                self.assertEqual(memory["recent_validations"][0]["status"], validation)
                self.assertEqual(memory["interview_changes"][after["id"]][0]["status"], change)
                self.assertEqual([p["action"] for p in report["priority_training"]],
                                 [] if change == "first_answer" else [ACTION])

"""Role-aware coaching through the same material, review and growth handlers."""
import json
from unittest import TestCase
from unittest.mock import patch

import test_api_contract as api
from core.coaching_mode import resolve_mode


JD = "处理客户支持请求，核实故障影响范围并安排恢复流程。组织跨团队培训并收集软件改进意见。"
Q1 = "客户说无法打开应用，你会怎么办？"
A1 = "我会先让客户重启应用。"
PRACTICE = "三位参会者看不到投影，你会如何核对影响范围，再决定是否切换设备？"
CRITERION = "先核实影响范围，再说什么情况需要切换设备。"
Q2 = "一场培训里学员反映看不到课件，你先做什么？"
A2 = "我会请其他学员分别尝试，核实影响范围再决定是否更换备用链接。"


def response(question=Q1, answer=A1):
    return {
        "summary": "下一步可以练习先判断受影响的人群。",
        "questions": [{"question": question, "evidence": answer, "score": 3,
                       "assessment": "先交代了处理方式，可以补充怎样定位受影响的人群。",
                       "next_practice": PRACTICE, "practice_criterion": CRITERION,
                       "skills": ["product_sense"]}],
        "jd_coverage": [{"requirement_id": "J1", "status": "partial", "source_line": 2, "evidence": answer},
                        {"requirement_id": "J2", "status": "covered", "source_line": 1, "evidence": question}],
        "gaps": [{"title": "界定影响范围", "evidence": answer, "canonical_gap_id": "metrics_experiment__definition"}],
        # A model cannot select the rubric or inject unrelated product scores.
        "coaching_mode": "pm", "score_summary": {"coach_score": 100},
        "skill_diagnosis": [{"skill_id": "product_sense", "score": 5, "evidence": answer}],
    }


class CoachingModeTests(TestCase):
    def setUp(self):
        fixture = api.ApiContractTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.call, self.store = fixture.request, fixture.interviews
        self.store.replace_all([])

    def create(self, role, *, day=1, question=Q1, answer=A1, mode="auto"):
        status, data = self.call("POST", "/api/interviews", {
            "company": "甲公司" if day == 1 else "乙公司", "date": f"2026-10-{day:02d}",
            "role": role, "job_description": JD, "coaching_mode": mode,
            "transcript": f"面试官：{question}\n候选人：{answer}",
        })
        self.assertEqual(status, 201, data)
        return "/api/interviews/" + data["interview"]["id"]

    def review(self, path, reply):
        with patch.object(api.web_app, "build_model") as provider:
            model = provider.return_value
            model.active_provider, model.model = "stub", "test-model"
            model.complete.return_value = json.dumps(reply, ensure_ascii=False)
            status, body = self.call("POST", path + "/review", {})
        self.assertEqual(status, 200, body)
        return model.complete.call_args_list[0].args[0], body["interview"]["review"]

    def test_auto_is_conservative_and_explicit_mode_wins(self):
        for role in ("产品经理", "资深增长产品经理", "Product Manager", "PM", "AI 产品实习生"):
            self.assertEqual(resolve_mode({"role": role}), "pm")
            self.assertEqual(resolve_mode({"role": role, "coaching_mode": "general"}), "general")
        for role in ("技术支持", "产品设计师", "产品运营", "项目经理 (PM)", "Product Marketing Manager", "实习生"):
            self.assertEqual(resolve_mode({"role": role}), "general")
        path = self.create("业务岗", mode="pm")
        prompt, review = self.review(path, response())
        self.assertIn("PM coaching skills", prompt)
        self.assertEqual(review["coaching_mode"], "pm")
        self.assertEqual(len(review["skill_diagnosis"]), 6)
        failure, _ = self.call("PUT", path, {"coaching_mode": "arbitrary", "expected_fields": {"coaching_mode": "pm"}})
        self.assertEqual(failure, 400)

    def test_general_review_preserves_evidence_and_concrete_exercise_without_specialist_scores(self):
        path = self.create("技术支持工程师")
        prompt, review = self.review(path, response())
        self.assertIn("技术支持工程师", prompt)
        self.assertIn("[J1] 处理客户支持请求", prompt)
        self.assertNotIn("PM coaching", prompt)
        self.assertNotIn("product_sense", prompt)
        self.assertEqual(review["scored_by"]["rubric_version"], "question-evidence-1.0")
        self.assertEqual(review["coaching_mode"], "general")
        self.assertEqual(review["skill_diagnosis"], [])
        self.assertIsNone(review["score_summary"]["coach_score"])
        self.assertEqual(review["review_quality"]["cited_questions"], 1)
        self.assertEqual(review["questions"][0]["score"], 3)
        self.assertEqual(review["questions"][0]["skills"], [])
        self.assertEqual(review["gaps"][0]["canonical_gap_id"], "other")
        self.assertEqual(review["jd_coverage"][0]["evidence_source"]["line"], 2)
        self.assertEqual(review["jd_coverage"][1]["status"], "unverified")
        action, = review["action_plan"]
        self.assertEqual((action["action"], action["success_criteria"]), (PRACTICE, [CRITERION]))
        self.assertEqual(action["coaching_check"]["source"]["quote"], A1)
        saved = self.call("GET", path)[1]["interview"]
        self.assertEqual(saved["coaching_mode"], "auto")
        self.assertEqual(saved["jd_profile"]["core_capabilities"], [])
        self.assertEqual(saved["review"]["coaching_mode"], "general")

    def test_changed_role_and_question_can_still_demonstrate_an_earlier_step(self):
        earlier = self.create("技术支持工程师")
        self.review(earlier, response())
        later = self.create("客户成功经理", day=2, question=Q2, answer=A2)
        preview = self.call("GET", later + "/memory-context")[1]["context"]
        self.assertEqual(preview["items"][0]["reason"], "answer_overlap")
        def complete(prompt):
            if "Reviewed interview records:" in prompt:
                records = json.loads(prompt.rsplit("Reviewed interview records:\n", 1)[1])
                first, last = [row["question_exchanges"][0] for row in records]
                return json.dumps({"answer_comparisons": [{
                    "before": {"source_id": first["source_id"], "line": 2},
                    "after": {"source_id": last["source_id"], "line": 2},
                    "title": "先界定影响范围", "interpretation": "本次首答先核实了影响范围，再选择处理方式。",
                    "next_step": "先确认是否所有学员受影响，再决定是否换链接。",
                }]})
            target, = json.loads(prompt.rsplit("evidence for this interview):\n", 1)[1])["action_targets"]
            return json.dumps({"questions": [{"question": Q2, "assessment": "首答给出了核实影响范围的办法。",
                                              "score": 4, "evidence": A2}],
                               "action_checks": [{"target_key": target["target_key"], "question": Q2,
                                                  "evidence": A2, "result": "demonstrated",
                                                  "reason": "先请其他学员核实，再决定是否切换链接。"}]})

        with patch.object(api.web_app, "build_model") as provider:
            model = provider.return_value
            model.active_provider, model.model = "stub", "test-model"
            model.complete.side_effect = complete
            status, body = self.call("POST", later + "/review", {})
            self.assertEqual(status, 200, body)
            status, body = self.call("POST", "/api/growth-report", {"scope": "personal"})
        self.assertEqual(status, 200, body)
        prompt = model.complete.call_args_list[-1].args[0]
        self.assertNotIn("PM skill framework", prompt)
        self.assertNotIn("product_sense", prompt)
        self.assertEqual(body["memory"]["coaching_modes"], {"pm": 0, "general": 2})
        self.assertFalse(body["memory"]["skill_summary"])
        self.assertEqual(body["memory"]["validation_summary"]["supported"], 1)
        pair, = body["report"]["answer_comparisons"]
        self.assertEqual([s["turns"][0]["text"] for s in pair["sources"]], [Q1, Q2])
        self.assertEqual([s["turns"][1]["text"] for s in pair["sources"]], [A1, A2])

    def test_specialist_history_cannot_impose_its_skill_scale_on_another_role(self):
        first = self.create("产品经理")
        self.review(first, response())
        later = self.create("客户经理", day=2, question=Q2, answer=A2)
        prompt, _ = self.review(later, response(Q2, A2))
        self.assertNotIn("product_sense", prompt)
        with patch.object(api.web_app, "build_model") as provider:
            model = provider.return_value
            model.complete.return_value = "{}"
            status, body = self.call("POST", "/api/growth-report", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["memory"]["coaching_modes"], {"pm": 1, "general": 1})
        self.assertNotIn("PM skill framework", model.complete.call_args[0][0])

    def test_mode_change_invalidates_previous_review_and_rejects_late_model_result(self):
        path = self.create("产品经理")
        _, review = self.review(path, response())
        code, body = self.call("PUT", path, {"coaching_mode": "general", "expected_fields": {"coaching_mode": "auto"}})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["interview"]["review_stale"])
        self.assertEqual(body["interview"]["jd_profile"]["core_capabilities"], [])
        with self.assertRaisesRegex(ValueError, "复盘方式已变更"):
            self.store.save_review(body["interview"]["id"], review)
        _, fresh = self.review(path, response())
        self.assertEqual(fresh["coaching_mode"], "general")

    def test_legacy_review_is_readable_until_the_user_selects_general(self):
        path = self.create("技术支持工程师", mode="pm")
        self.review(path, response())
        legacy = self.store.archive_snapshot()
        record, = legacy["interviews"]
        record.pop("coaching_mode")
        record["review"].pop("coaching_mode")
        record["review"]["questions"][0]["attempts"] = [{"answer": "我会先问影响范围。"}]
        self.store.replace_all(legacy)
        original = self.call("GET", path)[1]["interview"]
        self.assertFalse(original.get("review_stale"))
        self.assertEqual(len(original["review"]["skill_diagnosis"]), 6)
        code, data = self.call("PUT", path, {"coaching_mode": "general", "expected_fields": {"coaching_mode": "auto"}})
        self.assertEqual(code, 200, data)
        self.assertTrue(data["interview"]["review_stale"])
        saved, = data["interview"]["review"]["questions"]
        before, = original["review"]["questions"]
        for field in ("question_id", "question", "assessment", "attempts"):
            self.assertEqual(saved[field], before[field])
        self.assertEqual(saved["evidence_source"]["quote"], A1)
        self.assertIsNone(saved["first_answer_source"])

    def test_role_specific_jd_and_notes_do_not_default_to_product_skills(self):
        body = {"role": "技术支持工程师", "job_description": JD, "coaching_mode": "auto"}
        with patch.object(api.web_app, "build_model") as provider:
            code, data = self.call("POST", "/api/note-questions", body)
            provider.assert_not_called()
            self.assertEqual(code, 200)
            self.assertIn("客户支持", data["questions"][0]["question"])
            self.assertFalse(any(item.get("skill_id") for item in data["questions"]))
            provider.return_value.complete.return_value = json.dumps({
                "role_title": "技术支持工程师", "interview_focus": ["核实影响范围"]})
            code, data = self.call("POST", "/api/extract-jd", body)
            self.assertEqual(code, 200)
            self.assertEqual(data["jd_profile"]["question_topics"], ["核实影响范围"])
            self.assertFalse(data["jd_profile"]["core_capabilities"])
            provider.return_value.complete.return_value = json.dumps({"questions": [
                {"id": "hit_1", "question": "你如何排查这次故障？", "skill_id": "product_sense"}]})
            code, data = self.call("POST", "/api/note-questions", {**body, "resume_context": "做过一线支持。"})
            self.assertEqual(code, 200)
            self.assertNotIn("产品经理", provider.return_value.complete.call_args[0][0])
            self.assertFalse(any(item.get("skill_id") for item in data["questions"]))

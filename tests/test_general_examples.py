"""The two optional non-product examples must survive the same import and evidence checks."""
from unittest import TestCase
from unittest.mock import patch

import test_api_contract as api
from core.general_examples import example_review
from core.growth_comparison import report_exchanges
from core.practice_cases import CASE_DIR, practice_catalog


def payload(key):
    return {**practice_catalog()[key], "practice_case_id": key, "include_practice_review": True}


class GeneralExampleTests(TestCase):
    def setUp(self):
        fixture = api.ApiContractTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.request = fixture.request
        self.store = fixture.interviews
        self.store.replace_all([])

    @patch.object(api.web_app, "build_model")
    def test_import_both_without_model_or_pretending_practice_is_progress(self, provider):
        records = []
        for key in ("support-r1", "success-r1"):
            body = payload(key)
            status, data = self.request("POST", "/api/interviews", body)
            self.assertEqual(status, 201, data)
            path = "/api/interviews/" + data["interview"]["id"]
            record = self.request("GET", path)[1]["interview"]
            records.append(record)
            self.assertEqual(record["material_source"], "practice")
            review = record["review"]
            self.assertEqual(review["review_origin"], "general_example")
            self.assertEqual(review["coaching_mode"], "general")
            self.assertEqual(review["scored_by"]["provider"], "example")
            self.assertIsNone(review["score_summary"]["coach_score"])
            self.assertFalse(review["skill_diagnosis"])
            self.assertEqual(review["review_quality"]["cited_questions"], 2)
            self.assertEqual(len(review["jd_coverage"]), 3)
            for item in review["jd_coverage"] + review["strengths"] + review["gaps"]:
                source = item["evidence_source"]
                self.assertEqual(source["role"], "candidate")
                self.assertIn(source["quote"], record["transcript"].splitlines()[source["line"] - 1])
            first, second = review["questions"]
            self.assertNotEqual(first["question_id"], second["question_id"])
            self.assertNotEqual(first["advice_id"], second["advice_id"])
            exchanges = report_exchanges(record)
            self.assertEqual(len(exchanges), 2)
            for question, exchange in zip(review["questions"], exchanges):
                self.assertEqual([t["stage"] for t in exchange["turns"]],
                                 ["question", "first_answer", "follow_up", "supplement"])
                self.assertEqual(question["first_answer_source"]["quote"], exchange["turns"][1]["text"])
                self.assertTrue(question["assessment"] and question["practice_criterion"])
                self.assertNotEqual(question["question"], question["next_practice"])
            action, = review["action_plan"]
            self.assertEqual(action["coaching_check"]["status"], "cited")
            self.assertEqual(action["coaching_check"]["question_id"], first["question_id"])
            self.assertTrue(action["success_criteria"] and action["next_validation"])
            self.assertFalse(action["done"] or action["attempts"])
            self.assertEqual(self.request("POST", "/api/interviews", body)[0], 409)

        before, after = [report_exchanges(record)[0] for record in records]
        self.assertNotEqual(before["turns"][0]["text"], after["turns"][0]["text"])
        self.assertEqual(before["follow_up_scope"][0]["kind"], "original_requirement")
        self.assertEqual(after["follow_up_scope"][0]["kind"], "new_condition")
        self.assertIn("另一个办公室", before["turns"][3]["text"])
        self.assertIn("影响范围", after["turns"][1]["text"])
        memory = self.request("GET", "/api/growth-memory?scope=practice")[1]["memory"]
        self.assertEqual(memory["coaching_modes"], {"pm": 0, "general": 2})
        self.assertEqual(memory["validation_summary"]["supported"], 0)
        personal = self.request("GET", "/api/growth-memory?scope=personal")[1]["memory"]
        self.assertEqual(personal["reviewed_interviews"], 0)
        provider.assert_not_called()

    def test_no_published_feedback_after_material_or_mode_changes(self):
        body = payload("support-r1")
        for changed in ({"transcript": "面试官：另一道题\n候选人：不同的回答。"},
                        {"job_description": "另一岗位"}, {"coaching_mode": "pm"}):
            status, data = self.request("POST", "/api/interviews", {**body, **changed})
            self.assertEqual(status, 400, data)
            self.assertFalse(self.store.records())

    def test_a_correct_quote_from_the_wrong_question_is_rejected(self):
        case = practice_catalog()["support-r1"]
        report = (CASE_DIR / "reviews" / "support-r1.md").read_text(encoding="utf-8")
        wrong = report.replace("第 4 行「我会先让客户重启应用。」",
                               "第 9 行「我会请最先报障的客户在原设备上重新登录」", 1)
        with patch("pathlib.Path.read_text", return_value=wrong), self.assertRaisesRegex(ValueError, "已停止导入"):
            example_review(case)

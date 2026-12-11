"""Check practice feedback through the workbench's question routes."""
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_api_contract as api


class PracticeFeedbackTests(unittest.TestCase):
    def setUp(self):
        contract = api.ApiContractTests()
        contract.setUp()
        self.addCleanup(contract.tearDown)
        self.request = contract.request

    def reviewed_round(self, filename):
        source = Path(__file__).resolve().parents[1] / "app/web/cases" / filename
        text = source.read_text(encoding="utf-8")
        questions = []
        for opening, candidate in zip(text.splitlines(), text.splitlines()[1:]):
            if opening.startswith("面试官：") and candidate.startswith("候选人："):
                questions.append({"question": opening.partition("：")[2], "evidence": candidate.partition("：")[2],
                                  "next_practice": "说明你在原题中实际采用的判断依据。",
                                  "practice_criterion": "能指出首答中对应决策的一项可观察依据。"})
        model = Mock()
        model.complete.return_value = json.dumps({"questions": questions}, ensure_ascii=False)
        status, result = self.request("POST", "/api/interviews", {"company": "练习", "role": "PM", "transcript": text})
        self.assertEqual(status, 201)
        route = "/api/interviews/" + result["interview"]["id"]
        with patch.object(api.web_app, "build_model", return_value=model):
            status, result = self.request("POST", route + "/review", {})
        self.assertEqual(status, 200, result)
        return route, result["interview"]["review"]["questions"]

    def test_count_attempts_are_explained_and_persist_without_changing_growth(self):
        route, questions = self.reviewed_round("a-growth-r2.txt")
        question = next(q for q in questions if q["question"] == "报名转化率具体怎么算？")
        path = route + "/questions/" + question["question_id"] + "/attempts"
        snapshot = self.request("GET", "/api/growth-memory")[1]["memory"]["report_version"]
        for numerator, denominator, status in ((1, 3, "example_retry"), (1, 1, "example_correct")):
            result, body = self.request("POST", path, {
                "advice_id": question["advice_id"], "example_counts": {
                    "id": question["practice_example"]["id"], "numerator": numerator, "denominator": denominator},
            })
            self.assertEqual(result, 200, body)
            q = next(q for q in body["interview"]["review"]["questions"] if q["question_id"] == question["question_id"])
            feedback = q["attempts"][-1]["feedback"]
            self.assertEqual(feedback["status"], status)
            self.assertEqual(feedback["example"], question["practice_example"])
            if denominator == 3:
                self.assertIn("同一人", feedback["message"])
        for malformed in [{"id": "obsolete", "numerator": 1, "denominator": 1},
                          {"id": question["practice_example"]["id"], "numerator": True, "denominator": 1}]:
            self.assertEqual(self.request("POST", path, {
                "advice_id": question["advice_id"], "example_counts": malformed})[0], 400)
        reopened = self.request("GET", route)[1]["interview"]["review"]["questions"]
        history = next(q["attempts"] for q in reopened if q["question_id"] == question["question_id"])
        self.assertEqual([a["feedback"]["status"] for a in history], ["example_retry", "example_correct"])
        self.assertTrue(all(not q.get("attempts") for q in reopened if q["question_id"] != question["question_id"]))
        self.assertEqual(self.request("GET", "/api/growth-memory")[1]["memory"]["report_version"], snapshot)

    def test_open_responses_stay_self_checks_and_corrected_round_gets_no_old_exercise(self):
        route, questions = self.reviewed_round("a-growth-r3.txt")
        question = next(q for q in questions if q["question"] == "报名转化率具体怎么算？")
        self.assertNotIn("practice_example", question)
        path = route + "/questions/" + question["question_id"] + "/attempts"
        status, body = self.request("POST", path, {"advice_id": question["advice_id"], "response": "我会按人统计。"})
        self.assertEqual(status, 200, body)
        question = next(q for q in body["interview"]["review"]["questions"] if q["question_id"] == question["question_id"])
        feedback = question["attempts"][0]["feedback"]
        self.assertEqual(feedback["status"], "self_check")
        self.assertEqual(feedback["criteria"], ["能指出首答中对应决策的一项可观察依据。"])
        self.assertEqual(self.request("POST", path, {
            "advice_id": question["advice_id"], "example_counts": {
                "id": "user-conversion-counts-v1", "numerator": 1, "denominator": 1},
        })[0], 400)

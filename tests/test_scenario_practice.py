"""A synthetic situation is a rehearsal, never evidence from an interview."""
import json
import unittest

import test_api_contract as api
from test_target_retrieval import record


class ScenarioPracticeTests(unittest.TestCase):
    def setUp(self):
        fixture = api.ApiContractTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        fixture.interviews.replace_all([record(1), record(2)])
        self.request = fixture.request
        self.path = "/api/interviews/interview-1"
        self.original = self.request("GET", self.path)[1]["interview"]
        action, = self.original["review"]["action_plan"]
        self.route = self.path + "/actions/" + action["id"] + "/scenarios"
        self.payload = {
            "id": "one", "prompt": "请说说自己在团队中的贡献。",
            "scenario_id": "ownership-v1", "response": "只在自选练习中出现的文字",
            "expected_practice": next(a["action"] for a in self.memory()["open_actions"]
                                      if a["source_interview_id"] == "interview-1"),
        }

    def memory(self):
        return self.request("GET", "/api/growth-memory?scope=personal")[1]["memory"]

    def test_saved_answers_do_not_change_the_review_or_the_growth_report(self):
        before = self.memory()
        code, data = self.request("POST", self.route, self.payload)
        self.assertEqual(code, 200, data)
        self.assertEqual(len(data["attempts"]), 1)
        self.assertEqual(self.request("POST", self.route, self.payload), (200, data))
        retry = dict(self.payload, response="不同试答")
        self.assertEqual(self.request("POST", self.route, retry)[0], 409)
        self.assertEqual(len(self.request("POST", self.route, dict(retry, id="two"))[1]["attempts"]), 2)
        current = self.request("GET", self.path)[1]["interview"]
        self.assertEqual(current["review"], self.original["review"])
        self.assertEqual(current["scenario_attempts"][0]["response"], self.payload["response"])
        self.assertFalse(self.request("GET", "/api/interviews/interview-2")[1]["interview"].get("scenario_attempts"))
        after = self.memory()
        self.assertEqual(after["report_version"], before["report_version"])
        self.assertNotIn(self.payload["response"], json.dumps(after, ensure_ascii=False))

    def test_stale_or_misaddressed_answer_never_lands_on_another_exercise(self):
        for path, updates, status in [
            (self.route, {"response": "  "}, 400),
            (self.route, {"response": "字" * 4001}, 400),
            (self.route, {"expected_practice": "已被替换的建议"}, 409),
            (self.route.replace("interview-1", "interview-2"), {}, 409),
            (self.route.replace("interview-1", "missing"), {}, 404),
        ]:
            self.assertEqual(self.request("POST", path, dict(self.payload, **updates))[0], status)
        self.assertFalse(self.request("GET", self.path)[1]["interview"].get("scenario_attempts"))

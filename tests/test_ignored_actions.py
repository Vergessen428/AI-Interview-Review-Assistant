"""Ignoring a label affects future references, never the user's source material."""

import json
import unittest
from unittest.mock import patch

import test_api_contract as api
from test_target_retrieval import ACTION, ANSWER, record


TAG = "metrics_experiment__attribution"
OTHER = "metrics_experiment__definition"
TITLE = "缺少增量归因的历史标签"


class IgnoredActionTests(unittest.TestCase):
    def setUp(self):
        fixture = api.ApiContractTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.request, self.store = fixture.request, fixture.interviews
        self.old, self.current = record(1), record(2, answer="我会比较两组的报名用户数。")
        self.path = "/api/interviews/" + self.current["id"]
        self.old["review"]["gaps"] = [{"canonical_gap_id": TAG, "title": TITLE, "evidence": ANSWER}]
        self.old["review"]["action_plan"][0].update(source_gap_ids=[TAG], acceptance_note="手写的验收反馈")
        self.current["review"]["action_plan"] = []
        self.store.replace_all([self.old, self.current])

    def ignore(self, tag=TAG, *, scope="personal", ignored=True):
        status, data = self.request("PUT", f"/api/memory/gaps/{tag}?scope={scope}", {"ignored": ignored})
        self.assertEqual(status, 200, data)

    def memory(self):
        return self.request("GET", "/api/growth-memory?scope=personal")[1]["memory"]

    def context(self):
        return self.request("GET", self.path + "/memory-context")[1]["context"]

    def generate(self):
        with patch.object(api.web_app, "build_model") as provider:
            model = provider.return_value
            model.complete.return_value = json.dumps(self.current["review"])
            code, data = self.request("POST", self.path + "/review", {})
            self.assertEqual(code, 200, data)
            return model.complete.call_args_list[0].args[0]

    def test_ignore_excludes_scoped_goal_from_preview_aggregation_and_both_prompts(self):
        self.ignore(scope="practice")
        self.assertEqual(self.context()["candidate_count"], 1)
        self.assertEqual(self.memory()["open_action_count"], 1)
        self.ignore()
        preview = self.context()
        self.assertEqual((preview["mode"], preview["candidate_count"], preview["items"]), ("preview", 0, []))
        memory = self.memory()
        self.assertFalse(memory["open_actions"] or memory["recent_validations"] or memory["recurring_gaps"])
        self.assertFalse(sum(memory["validation_summary"].values()))
        self.assertFalse(memory["interview_changes"][self.current["id"]])
        prompt = self.generate()
        self.assertFalse(json.loads(prompt.rsplit("evidence for this interview):\n", 1)[1])["action_targets"])
        with patch.object(api.web_app, "build_model") as provider:
            model = provider.return_value
            model.complete.return_value = "{}"
            code, data = self.request("POST", "/api/growth-report", {"scope": "personal"})
            self.assertEqual(code, 200, data)
            growth_prompt = model.complete.call_args.args[0]
        for text in (prompt, growth_prompt):
            for hidden in (ACTION, TITLE, "手写的验收反馈"):
                self.assertNotIn(hidden, text)
        self.assertIn(ANSWER, growth_prompt)  # The statement itself remains interview evidence.
        self.ignore(ignored=False)
        self.assertEqual(self.memory()["open_actions"][0]["acceptance_note"], "手写的验收反馈")
        self.assertEqual(self.context()["selected_count"], 0)  # Actual generation had no target.

    def test_ignore_does_not_rewrite_a_completed_generation(self):
        self.assertIn(ACTION, self.generate())
        snapshot = self.context()
        self.assertEqual(snapshot["mode"], "review")
        self.assertTrue(snapshot["items"][0]["sent_to_model"])
        self.ignore()
        self.assertEqual(self.context(), snapshot)
        self.assertNotIn(ACTION, self.generate())
        self.assertEqual(self.context()["candidate_count"], 0)

    def test_all_explicit_tags_must_be_ignored_and_text_never_creates_a_link(self):
        action = self.old["review"]["action_plan"][0]
        action["source_gap_ids"] = [TAG, OTHER]
        manual = "我自己写的练习，提到" + TITLE
        self.old["review"]["action_plan"].append({**action, "id": "other", "source_gap_ids": [], "action": manual})
        self.store.replace_all([self.old, self.current])
        for tag, actions in ((TAG, {ACTION, manual}), (OTHER, {manual})):
            self.ignore(tag)
            memory = self.memory()
            changes = memory["interview_changes"][self.current["id"]]
            self.assertEqual({a["action"] for a in memory["open_actions"]}, actions)
            self.assertEqual({a["title"] for a in changes}, actions)
            self.assertEqual({a["action"] for a in self.context()["items"]}, actions)

"""Keep retrospective writing out of the interview evidence and model context."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import test_api_contract as api
from test_target_retrieval import ANSWER, OPENING, record

AFTER = "只在回家后补的随机分组说明。"
LEGACY = "【面后速记】\nQ: 面完才想到什么？\nA: " + AFTER
REWRITE = "这是新写的改答，仅供练习。"
SPOKEN = f"面试官：{OPENING}\n候选人：我会比较转化率。"


class MaterialSourceTests(unittest.TestCase):
    def setUp(self):
        fixture = api.ApiContractTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.store, self.request = fixture.interviews, fixture.request

    def create(self, **fields):
        status, payload = self.request("POST", "/api/interviews", {
            "company": "乙公司", "role": "增长产品经理", "date": "2026-09-12", **fields})
        self.assertEqual(status, 201, payload)
        return "/api/interviews/" + payload["interview"]["id"]

    def test_notes_can_be_saved_and_reopened_without_a_model(self):
        with patch.object(api.web_app, "build_model") as provider:
            for body in ({}, {"job_description": "负责增长产品与数据分析"}):
                status, data = self.request("POST", "/api/note-questions", body)
                self.assertEqual(status, 200)
                self.assertTrue(data["questions"])
            for fields in ({"transcript": LEGACY}, {"personal_notes": AFTER}, {"note_rehearsal": REWRITE}):
                path = self.create(**fields)
                saved = self.request("GET", path)[1]["interview"]
                self.assertFalse(saved.get("transcript"))
                self.assertIn(REWRITE if "note_rehearsal" in fields else AFTER,
                              saved.get("note_rehearsal") or saved.get("personal_notes"))
                for body in ({}, {"async": True}):
                    status, failure = self.request("POST", path + "/review", body)
                    self.assertEqual((status, failure.get("code")), (400, "notes_only"))
            provider.assert_not_called()

    def test_notes_do_not_enter_review_prompt_or_invalidate_spoken_answers(self):
        path = self.create(transcript=SPOKEN + "\n" + LEGACY, personal_notes="原有备忘", note_rehearsal=REWRITE)
        with patch.object(api.web_app, "build_model") as provider:
            model = provider.return_value
            model.complete.return_value = json.dumps({"questions": [
                {"question": OPENING, "evidence": "我会比较转化率。", "assessment": "首答缺少实验设计。"}]})
            status, data = self.request("POST", path + "/review", {})
            self.assertEqual(status, 200, data)
            self.assertTrue(model.complete.called)
            for call in model.complete.call_args_list:
                for private in (AFTER, REWRITE, "原有备忘"):
                    self.assertNotIn(private, call.args[0])
        saved = data["interview"]
        self.assertEqual(saved["transcript"], SPOKEN)
        self.assertIn(AFTER, saved["personal_notes"])
        self.assertTrue(saved["personal_notes"].startswith("原有备忘"))
        def memory():
            return self.request("GET", "/api/growth-memory?scope=personal")[1]["memory"]
        version = memory()["report_version"]
        status, body = self.request("PUT", path, {"personal_notes": "再练一次", "note_rehearsal": AFTER,
                                                  "expected_fields": {k: saved[k] for k in ("personal_notes", "note_rehearsal")}})
        self.assertEqual(status, 200, body)
        self.assertFalse(body["interview"].get("review_stale"))
        self.assertEqual(version, memory()["report_version"])
        status, body = self.request("PUT", path, {"transcript": "", "expected_fields": {"transcript": SPOKEN}})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["interview"]["review_stale"])
        self.assertEqual(memory()["reviewed_interviews"], 0)

    def test_get_protects_legacy_attempts_without_writing_the_archive(self):
        old = record(1)
        old["transcript"] += "\n" + LEGACY
        old["review"]["unmatched_practice"] = [{"attempt": "原先的独立试答"}]
        self.store.replace_all([old])
        raw = Path(self.store.path).read_bytes()
        for _ in range(2):
            saved = self.request("GET", "/api/interviews/" + old["id"])[1]["interview"]
            self.assertTrue(saved["notes_separated"] and saved["review_stale"])
            self.assertEqual(saved["personal_notes"].count(AFTER), 1)
            self.assertEqual(saved["review"]["unmatched_practice"], old["review"]["unmatched_practice"])
            self.assertNotIn(AFTER, saved["transcript"])
        self.assertEqual(Path(self.store.path).read_bytes(), raw)

    def test_trace_distinguishes_preview_from_review_and_rechecks_old_sources(self):
        first, second = record(1), record(2)
        self.store.replace_all([first, second])
        path = "/api/interviews/" + second["id"]
        context = lambda: self.request("GET", path + "/memory-context")[1]["context"]
        with patch.object(api.web_app, "build_model") as provider:
            preview = context()
            self.assertEqual(preview["mode"], "preview")
            self.assertFalse(preview["items"][0]["sent_to_model"])
            provider.assert_not_called()
            provider.return_value.complete.return_value = json.dumps(second["review"])
            status, result = self.request("POST", path + "/review", {})
            self.assertEqual(status, 200, result)
        trace = context()
        self.assertEqual(trace["mode"], "review")
        item, = trace["items"]
        self.assertTrue(item["sent_to_model"])
        self.assertEqual(item["source"]["quote"], ANSWER)
        self.assertEqual((item["match"]["line"], item["match"]["role"]), (1, "interviewer"))
        self.assertEqual((item["adjacent"]["role"], item["adjacent"]["line"]), ("candidate", 2))
        updated = self.store.records()
        prior = next(r for r in updated if r["id"] == first["id"])
        prior["review"]["action_plan"][0]["action"] = "换了一条建议"
        self.store.replace_all(updated)
        self.assertEqual(context()["unavailable"], 1)
        self.assertFalse(context()["items"])
        self.store.replace_all([r for r in updated if r["id"] != first["id"]])
        self.assertNotIn(ANSWER, json.dumps(context(), ensure_ascii=False))
        self.assertEqual(self.request("GET", "/api/interviews/unknown/memory-context")[0], 404)

"""Return to the chosen question through the workspace's normal HTTP handlers."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import test_api_contract
import web_app
from core.interview_store import InterviewStore
from core.practice_cases import practice_catalog, practice_question_outline


class QuestionRevisitTests(unittest.TestCase):
    ProbeHandler = test_api_contract.ApiContractTests.ProbeHandler
    request = test_api_contract.ApiContractTests.request

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = InterviewStore(str(Path(folder.name) / "interviews.json"))
        store_patch = patch.object(web_app, "STORE", self.store)
        store_patch.start()
        self.addCleanup(store_patch.stop)

    def add_round(self, day, title, answer, company="甲公司"):
        status, result = self.request("POST", "/api/interviews", {
            "date": day, "company": company, "role": "PM", "round_name": "业务面",
            "transcript": f"面试官：{title}\n候选人：{answer}",
        })
        self.assertEqual(status, 201, result)
        rid = result["interview"]["id"]
        self.store.save_review(rid, {"questions": [{"question": title, "evidence": answer,
                                                    "evidence_quality": "verified"}]})
        _, result = self.request("GET", "/api/interviews/" + rid)
        return rid, result["interview"]["review"]["questions"][0]

    def mutate(self, key, action, **values):
        return self.request("POST", "/api/question-revisit", {
            "action": action, "interview_id": key[0], "question_id": key[1]["question_id"], **values})

    def snapshot(self):
        return self.request("GET", "/api/interviews")[1]["question_revisit"]

    def test_durable_pin_trial_note_and_later_source(self):
        title = "如何验证改版有效？"
        key = self.add_round("2026-05-10", title, "我先看报名人数。")
        rid, q = key
        self.add_round("2026-05-11", "怎么决定上线时间？", "我看迭代窗口。")
        self.add_round("2026-05-10", title, "同一天，先后未知。")
        self.assertIsNone(self.snapshot())
        self.assertEqual(self.mutate(key, "pin")[0], 200)
        self.assertEqual(self.snapshot()["first_answer"]["quote"], "我先看报名人数。")
        self.assertIsNone(self.snapshot()["later"])
        path = "/api/interviews/" + rid + "/questions/" + q["question_id"] + "/attempts"
        self.assertEqual(self.request("POST", path, {"advice_id": q["advice_id"], "response": "我先说对照组。"})[0], 200)
        self.assertEqual(self.mutate(key, "note", previous_note="", note="哪些用户进对照组？")[0], 200)
        self.assertEqual(self.mutate(key, "note", previous_note="", note="过期改动")[0], 400)
        other = self.add_round("2026-05-15", title, "按用户随机分组。", "乙公司")
        with patch.object(web_app, "STORE", InterviewStore(self.store.path)):
            view = self.snapshot()
            self.assertEqual(view["attempt"]["response"], "我先说对照组。")
            self.assertEqual(view["note"], "哪些用户进对照组？")
            self.assertEqual(view["later"]["interview"]["id"], other[0])
            self.assertEqual(view["later"]["question_id"], other[1]["question_id"])
            self.assertEqual(view["later"]["first_answer"]["quote"], "按用户随机分组。")
            self.assertEqual(view["later"]["first_answer"]["role"], "candidate")
            self.assertEqual(view["later"]["first_answer"]["line"], 2)
            self.assertEqual(self.mutate(other, "pin")[0], 200)
            self.assertEqual(self.snapshot()["note"], "")
            self.assertEqual(self.mutate(key, "unpin")[0], 400)
            self.assertEqual(self.mutate(other, "unpin")[0], 200)
            self.assertIsNone(self.snapshot())
            self.assertEqual(self.mutate(key, "pin")[1]["question_revisit"]["note"], "哪些用户进对照组？")


    def test_imported_example_cannot_supply_later_personal_evidence(self):
        case = practice_catalog()["a-growth-r2"]
        block = practice_question_outline(case["transcript"])[0]
        title = block["question"]
        original = self.add_round("2026-09-01", title, "我先问对照条件。")
        status, imported = self.request("POST", "/api/interviews", {
            **case, "practice_case_id": case["id"]})
        self.assertEqual(status, 201)
        rid = imported["interview"]["id"]
        self.store.save_review(rid, {"questions": [{"question": title, "evidence": block["first_answer"],
                                                     "evidence_quality": "verified"}]})
        self.assertEqual(self.mutate(original, "pin")[0], 200)
        self.assertIsNone(self.snapshot()["later"])
        _, row = self.request("GET", "/api/interviews/" + rid)
        q = row["interview"]["review"]["questions"][0]
        self.assertTrue(self.mutate((rid, q), "pin")[1]["question_revisit"]["interview"]["practice"])
        self.add_round("2026-12-01", title, "我先对齐周期。")
        self.assertIsNone(self.snapshot()["later"])

    def test_source_removal_or_ambiguity_disqualifies_later_match(self):
        title = "怎么选核心指标？"
        original = self.add_round("2026-06-01", title, "我统计报名人数。")
        later = self.add_round("2026-06-08", title, "我定义报名用户占比。")
        self.mutate(original, "pin")
        self.assertIsNotNone(self.snapshot()["later"])
        self.store.save_review(later[0], {"questions": [{"question": title}, {"question": title}]})
        self.assertIsNone(self.snapshot()["later"])
        self.store.clear_transcripts()
        self.assertIsNone(self.snapshot()["first_answer"])
        self.assertEqual(self.mutate(original, "pin")[0], 400)
        self.assertEqual(self.mutate(original, "unpin")[0], 200)

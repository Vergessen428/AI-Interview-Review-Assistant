"""Case imports use the regular create route and the same lock as ordinary interview writes."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

import test_api_contract as api


class PracticeCaseImportTests(unittest.TestCase):
    def setUp(self):
        contract = api.ApiContractTests()
        contract.setUp()
        self.addCleanup(contract.tearDown)
        self.request = contract.request
        self.archive = Path(contract.interviews.path)
        self.store = contract.interviews
        folder = Path(api.ROOT) / "app" / "web" / "cases"
        catalog = json.loads((folder / "catalog.json").read_text())
        self.payloads = {
            row["id"]: {**row, "practice_case_id": row["id"], "transcript": (folder / (row["id"] + ".txt")).read_text()}
            for row in catalog
        }

    def submit_together(self, *payloads):
        ready = Barrier(len(payloads))
        def submit(payload):
            ready.wait(timeout=5)
            return self.request("POST", "/api/interviews", payload)
        with ThreadPoolExecutor(max_workers=len(payloads)) as workers:
            return list(workers.map(submit, payloads))

    def test_two_drafts_store_only_the_winning_body_and_return_its_id(self):
        case = self.payloads["a-growth-r1"]
        submissions = self.submit_together({**case, "transcript": "第一个窗口的草稿。"},
                                           {**case, "transcript": "第二个窗口的草稿。"})
        (created, saved), (conflict, error) = sorted(submissions)
        self.assertEqual((created, conflict, error["code"]), (201, 409, "practice_case_exists"))
        winner = saved["interview"]
        self.assertEqual(error["interview_id"], winner["id"])
        detail = self.request("GET", "/api/interviews/" + winner["id"])[1]["interview"]
        self.assertEqual((detail["transcript"], detail["practice_case_id"]), (winner["transcript"], "a-growth-r1"))
        rows = self.request("GET", "/api/interviews")[1]["interviews"]
        self.assertEqual([row["id"] for row in rows if row.get("practice_case_id") == "a-growth-r1"], [winner["id"]])

    def test_simultaneous_different_rounds_share_their_position(self):
        submissions = self.submit_together(self.payloads["a-growth-r1"], self.payloads["a-growth-r2"])
        self.assertEqual([status for status, _ in submissions], [201, 201])
        self.assertEqual(len({data["interview"]["application_id"] for _, data in submissions}), 1)

    def test_only_exact_unmarked_archives_match_and_personal_records_remain_independent(self):
        case = self.payloads["a-growth-r1"]
        manual = {k: v for k, v in case.items() if k != "practice_case_id"}
        status, response = self.request("POST", "/api/interviews", {**manual, "transcript": "我的个人面试笔记。"})
        self.assertEqual(status, 201)
        personal = response["interview"]
        aid = personal["application_id"]
        self.assertNotIn("practice_case_id", self.request("GET", "/api/interviews/" + personal["id"])[1]["interview"])
        self.assertEqual(self.request("POST", "/api/interviews", {**manual, "application_id": aid,
                                                                 "transcript": "另一份个人记录。"})[0], 201)
        old = self.request("POST", "/api/interviews", {**manual, "application_id": aid})[1]["interview"]
        self.assertNotIn("practice_case_id", old)
        original = self.archive.read_bytes()
        detail = self.request("GET", "/api/interviews/" + old["id"])[1]["interview"]
        rows = self.request("GET", "/api/interviews")[1]["interviews"]
        self.assertEqual(detail["practice_case_id"], case["practice_case_id"])
        self.assertEqual([r["id"] for r in rows if r.get("practice_case_id")], [old["id"]])
        status, error = self.request("POST", "/api/interviews", {**case, "transcript": "未提交的改写。"})
        self.assertEqual((status, error["interview_id"]), (409, old["id"]))
        self.assertEqual(self.archive.read_bytes(), original)

    def test_editing_an_exact_old_copy_remembers_its_source_only_for_the_same_round(self):
        case = self.payloads["a-growth-r1"]
        manual = {k: v for k, v in case.items() if k != "practice_case_id"}
        for changed, keep in (({"date": "2026-12-24"}, False), ({}, True)):
            old = self.request("POST", "/api/interviews", manual)[1]["interview"]
            path = "/api/interviews/" + old["id"]
            status, data = self.request("PUT", path, {**manual, "application_id": old["application_id"],
                                                       "transcript": "我的改写和补充。", **changed})
            self.assertEqual(status, 200, data)
            restored = self.request("GET", path)[1]["interview"]
            self.assertEqual(restored.get("practice_case_id"), case["practice_case_id"] if keep else None)
        status, error = self.request("POST", "/api/interviews", case)
        self.assertEqual((status, error["interview_id"]), (409, old["id"]))

    def test_pre_expansion_transcript_still_opens_the_same_case(self):
        case = self.payloads["a-growth-r2"]
        manual = {k: v for k, v in case.items() if k != "practice_case_id"}
        manual["transcript"] = "\n".join(case["transcript"].strip().splitlines()[:6])
        old = self.request("POST", "/api/interviews", manual)[1]["interview"]
        path = "/api/interviews/" + old["id"]
        self.assertEqual(self.request("GET", path)[1]["interview"]["practice_case_id"], case["practice_case_id"])
        self.assertEqual(self.request("POST", "/api/interviews", case)[0], 409)

    def test_unknown_source_and_changed_metadata_cannot_claim_a_case(self):
        case = self.payloads["a-growth-r1"]
        original = self.archive.read_bytes()
        for changes in ({"practice_case_id": "../../wrong"}, {"practice_case_id": []}, {"date": "2026-01-01"},
                        {"team": "新团队"}, {"company": "另一家公司"}, {"role": "其他岗位"}, {"round_name": "业务四面"}):
            with self.subTest(changes=changes):
                self.assertEqual(self.request("POST", "/api/interviews", {**case, **changes})[0], 400)
        self.assertEqual(self.archive.read_bytes(), original)

    def test_same_metadata_personal_interview_does_not_block_import_into_selected_position(self):
        case = self.payloads["a-growth-r1"]
        personal = {k: v for k, v in case.items() if k != "practice_case_id"}
        personal["transcript"] = "这是我自己的回答。"
        first = self.request("POST", "/api/interviews", personal)[1]["interview"]
        self.assertEqual(self.request("POST", "/api/interviews", personal)[0], 201)
        status, error = self.request("POST", "/api/interviews", case)
        self.assertEqual(status, 400)
        self.assertIn("选择", error["error"])
        status, data = self.request("POST", "/api/interviews", {**case, "application_id": first["application_id"]})
        self.assertEqual(status, 201, data)
        saved = data["interview"]
        self.assertEqual(saved["application_id"], first["application_id"])
        self.assertNotEqual(saved["id"], first["id"])

    def test_reviewed_practice_uses_checked_archive_and_normal_growth_route(self):
        positions, ids = set(), []
        with patch.object(api.web_app, "build_model") as provider:
            for key, case in self.payloads.items():
                payload = {**case, "include_practice_review": True, "review": {"summary": "客户端伪造"}}
                status, response = self.request("POST", "/api/interviews", payload)
                self.assertEqual(status, 201, str(response)[:160])
                interview = response["interview"]
                positions.add(interview["application_id"])
                ids.append(interview["id"])
                detail = self.request("GET", "/api/interviews/" + ids[-1])[1]["interview"]
                review = detail["review"]
                self.assertEqual(review["review_origin"], "practice_replay")
                self.assertNotEqual(review["summary"], payload["review"]["summary"])
                self.assertEqual(len(review["questions"]), 5)
                self.assertTrue(all(q["first_answer_source"] and q["advice_id"] and q["evidence_source"]
                                    for q in review["questions"]))
                self.assertEqual(len(review["skill_diagnosis"]), 6)
                self.assertIn(review["action_plan"][0]["coaching_check"]["question_id"],
                              [q["question_id"] for q in review["questions"]])
                self.assertEqual(self.request("POST", "/api/interviews", payload)[0], 409)
            self.assertEqual(len(positions), 3)
            status, data = self.request("GET", "/api/growth-memory?scope=practice")
            self.assertEqual(status, 200)
            memory = data["memory"]
            self.assertEqual(memory["reviewed_interviews"], 5)
            self.assertEqual({r["id"] for r in memory["timeline"]}, set(ids))
            personal = self.request("GET", "/api/growth-memory?scope=personal")[1]["memory"]
            self.assertEqual(personal["reviewed_interviews"], 0)
            provider.assert_not_called()
            provider.return_value.complete.return_value = '{"summary":"本次使用替身模型"}'
            status, result = self.request("POST", "/api/growth-report", {"scope":"practice"})
            self.assertEqual(status, 200, str(result)[:160])
            provider.return_value.complete.assert_called_once()
            prompt = provider.return_value.complete.call_args.args[0]
            for phrase in ("怎么判断报名增长", "排除它的影响", "比较实验组和对照组的报名率", "总浏览量"):
                self.assertIn(phrase, prompt, phrase)
            self.assertNotIn("客户端伪造", prompt)
            self.assertEqual(result["memory"]["reviewed_interviews"], 5)

    def test_replay_fails_closed_and_edits_remain_possible(self):
        case = self.payloads["a-growth-r1"]
        original = self.archive.read_bytes()
        for delta in ({"transcript": case["transcript"] + "改写"}, {"job_description": "其他 JD"},
                      {"resume_context": "个人简历"}, {"personal_notes": "个人笔记"},
                      {"research_context": [{"title": "新增资料"}]}, {"jd_analysis":{"role": "新岗位"}}):
            with self.subTest(keys=list(delta)):
                status, _ = self.request("POST", "/api/interviews",
                                         {**case, **delta, "include_practice_review": True})
                self.assertEqual(status, 400)
                self.assertEqual(self.archive.read_bytes(), original)
        later = {**case, "transcript": case["transcript"] + "改写"}
        status, data = self.request("POST", "/api/interviews", later)
        self.assertEqual(status, 201)
        self.assertIsNone(data["interview"]["review"])
        self.assertEqual(self.request("POST", "/api/interviews", {**case, "include_practice_review": True})[0], 409)
        saved = self.request("GET", "/api/interviews/" + data["interview"]["id"])[1]["interview"]
        self.assertEqual(saved["transcript"], later["transcript"])
        self.assertIsNone(saved["review"])

    def test_workspace_visibility_isolates_all_three_directories(self):
        root = self.archive.parent.resolve()
        for public, practice, expected in (
            (False, False, root), (False, True, root / "practice"),
            (True, False, root / "public-demo"), (True, True, root / "public-demo"),
        ):
            path = api.web_app.workspace_data_root(str(root), public_demo=public, practice=practice)
            self.assertEqual(Path(path), expected)

    def test_restart_does_not_reseed_cleared_rounds_or_overwrite_saved_answers(self):
        original = self.archive.read_bytes()
        self.assertFalse(self.store.seed_practice_archive())
        self.assertEqual(self.archive.read_bytes(), original)
        with TemporaryDirectory() as folder:
            file = str(Path(folder) / "interviews.json")
            fresh = api.InterviewStore(file)
            self.assertTrue(fresh.seed_practice_archive())
            self.assertEqual(len(fresh.workspace()["applications"]), 5)
            self.assertEqual(len(fresh.list()), 7)
            record = fresh.get("a-growth-r2")
            question = record["review"]["questions"][1]
            fresh.add_question_attempt(record["id"], question["question_id"], question["advice_id"], "",
                                       counts={"id": question["practice_example"]["id"],
                                               "numerator": 1, "denominator": 1})
            reopened = api.InterviewStore(file)
            self.assertFalse(reopened.seed_practice_archive())
            questions = reopened.get(record["id"])["review"]["questions"]
            self.assertEqual([len(q.get("attempts", [])) for q in questions], [0, 1, 0, 0, 0])
            self.assertEqual(questions[1]["attempts"][0]["feedback"]["status"], "example_correct")
            reopened.replace_all([])
            self.assertFalse(reopened.seed_practice_archive())
            self.assertEqual(reopened.list(), [])

    def test_replay_respects_the_selected_coaching_mode(self):
        from core.practice_cases import practice_catalog
        before = self.archive.read_bytes()
        for key, mode in [("support-r1", "pm"), ("a-growth-r1", "general")]:
            case = {**practice_catalog()[key], "practice_case_id": key,
                    "coaching_mode": mode, "include_practice_review": True}
            code, data = self.request("POST", "/api/interviews", case)
            self.assertEqual(code, 400, data)
            self.assertIn("复盘方式", data["error"])
        self.assertEqual(before, self.archive.read_bytes())

    def test_mismatched_historical_citations_are_not_imported(self):
        from core.practice_cases import CASE_DIR, practice_catalog
        from core.practice_replay import _replay_review

        case = practice_catalog()["a-growth-r1"]
        text = (CASE_DIR / "reviews" / "a-growth-r1.md").read_text(encoding="utf-8")
        source = next(line for line in text.splitlines() if line.startswith("评语依据 · "))
        for replacement in ("评语依据 · 第 1 行「怎么判断报名增长是提醒功能带来的？」",
                            "评语依据 · 第 6 行「我用报名人数除以页面访问次数。」"):
            with self.assertRaises(ValueError):
                _replay_review(case, text.replace(source, replacement, 1))

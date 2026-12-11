"""Case imports use the regular create route and the same lock as ordinary interview writes."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import unittest

import test_api_contract as api


class PracticeCaseImportTests(unittest.TestCase):
    def setUp(self):
        contract = api.ApiContractTests()
        contract.setUp()
        self.addCleanup(contract.tearDown)
        self.request = contract.request
        self.archive = Path(contract.interviews.path)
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

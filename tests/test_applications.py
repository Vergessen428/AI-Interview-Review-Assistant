"""Application, per-round snapshots, and old archives through the workbench routes."""
import hashlib
import io
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import test_api_contract as api


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.contract = api.ApiContractTests()
        self.contract.setUp()
        self.addCleanup(self.contract.tearDown)
        self.store = self.contract.interviews
        self.store.replace_all([])

    def call(self, method, path, payload=None, expected=200):
        handler = self.contract.ProbeHandler(path, payload)
        getattr(handler, "do_" + method)()
        self.assertEqual(len(handler.responses), 1)
        status, data = handler.responses[0]
        self.assertEqual(status, expected, data)
        return data

    def new_application(self, company="甲公司", team="", **fields):
        data = self.call("POST", "/api/applications", {"company": company, "role": "产品经理", "team": team, **fields}, 201)
        return data["application"]["id"]

    def new_round(self, aid, name, **fields):
        return self.call("POST", "/api/interviews", {
            "application_id": aid, "round_name": name,
            "transcript": "面试官：怎么验证？\n候选人：我会做对照实验。", **fields,
        }, 201)["interview"]

    def test_two_companies_three_openings_five_rounds_and_distinct_quick_entry(self):
        a, b, c = self.new_application(team="策略"), self.new_application(team="增长"), self.new_application("乙公司")
        for aid, name in [(a, "业务一面"), (a, "业务二面"), (a, "业务三面"), (b, "业务一面"), (c, "业务一面")]:
            self.new_round(aid, name)
        workspace = self.call("GET", "/api/interviews")
        expected = {a: ["业务一面", "业务二面", "业务三面"], b: ["业务一面"], c: ["业务一面"]}
        for group in workspace["applications"]:
            rows = [r for r in workspace["interviews"] if r["application_id"] == group["id"]]
            self.assertCountEqual([r["round_name"] for r in rows], expected[group["id"]])
            self.assertEqual(group["round_count"], len(rows))
            self.assertTrue(all(r["application_team"] == group["team"] for r in rows))
        self.assertEqual(len(workspace["applications"]), 3)
        self.assertEqual(workspace["applications"], self.call("GET", "/api/applications")["applications"])
        quick = {"company": "甲公司", "role": "产品经理", "team": "策略", "transcript": "用户新建"}
        entry = self.call("POST", "/api/interviews", quick, 201)["interview"]
        self.assertNotIn(entry["application_id"], {a, b, c})

    def test_round_snapshots_and_application_defaults(self):
        old_text = "投递时的简历，负责需求分析、指标设计、团队推进和交付后的跟踪评估。"
        new_text = "后来修改的简历，新增跨团队项目、单次迭代结果和重新定义指标的案例。"
        resume = self.call("POST", "/api/resumes", {"name": "简历 A", "content": old_text}, 201)["resume"]
        aid = self.new_application(job_description="第一版 JD", resume_id=resume["id"])
        first = self.new_round(aid, "一面")
        self.call("PUT", "/api/resumes/" + resume["id"], {"name": "简历 B", "content": new_text})
        # Changing the library asset never implicitly refreshes the application snapshot.
        second = self.new_round(aid, "二面")
        self.call("PATCH", "/api/applications/" + aid, {"job_description": "第三版 JD", "resume_id": resume["id"]})
        third = self.new_round(aid, "三面")
        fourth = self.new_round(aid, "加面", job_description="", resume_id="")
        fields = ("job_description", "resume_name", "resume_context")
        for entry, values in [
            (first, ("第一版 JD", "简历 A", old_text)), (second, ("第一版 JD", "简历 A", old_text)),
            (third, ("第三版 JD", "简历 B", new_text)), (fourth, ("", "", "")),
        ]:
            actual = self.call("GET", "/api/interviews/" + entry["id"])["interview"]
            self.assertEqual(tuple(actual[key] for key in fields), values)
        broken = {"application_id": "missing", "transcript": "有效转写"}
        for aid in ("missing", {"id": "wrong"}):
            self.call("POST", "/api/interviews", {**broken, "application_id": aid}, 400)
        self.assertEqual(len(self.call("GET", "/api/interviews")["interviews"]), 4)

    def test_full_resume_tail_survives_application_and_normal_round_body(self):
        tail = "最后一段项目复盘。"
        text = "验" * (24000 - len(tail)) + tail
        resume = self.call("POST", "/api/resumes", {"name": "长简历", "content": text}, 201)["resume"]
        aid = self.new_application(resume_id=resume["id"], job_description="岗位要求" * 3000)
        defaults = self.call("GET", "/api/applications")["applications"][0]
        body = json.dumps({"application_id": aid, "round_name": "三面", "transcript": "问答" * 16000,
                           "job_description": defaults["job_description"], "resume_context": defaults["resume_context"]},
                          ensure_ascii=False).encode("utf-8")
        self.assertGreater(len(body), 120000)
        handler = self.contract.ProbeHandler("/api/interviews")
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.read_json_body = api.web_app.AssistantHandler.read_json_body.__get__(handler)
        handler.do_POST()
        self.assertEqual(handler.responses[0][0], 201)
        saved = handler.responses[0][1]["interview"]
        self.assertEqual(defaults["resume_context"], text)
        self.assertEqual(self.call("GET", "/api/interviews/" + saved["id"])["interview"]["resume_context"], text)

    def test_legacy_reads_are_nonmutating_moves_keep_practice_and_evidence(self):
        sample = api.web_app.sample_reviewed_interview()
        old = {"company": "甲公司", "role": "产品经理", "job_description": "旧 JD", "resume_context": "旧简历",
               "transcript": "面试官：你如何验证？\n候选人：我会看实验结果。"}
        first = {**old, "id": "one", "round_name": "一面", "review": {"questions": [
            {"question": "你如何验证？", "evidence": "我会看实验结果。", "evidence_quality": "verified",
             "next_practice": "交代对照组"}
        ]}}
        second = {**old, "id": "two", "round_name": "二面"}
        raw = [first, second, *[{**sample, "id": f"demo-{i}"} for i in range(3)]]
        archive = Path(self.store.path)
        archive.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        before = archive.read_bytes()
        workspace = self.call("GET", "/api/interviews")
        groups = {item["id"]: item for item in workspace["applications"]}
        self.assertEqual({key: value["round_count"] for key, value in groups.items()},
                         {"legacy-one": 1, "legacy-two": 1, "builtin-demo": 1})
        self.assertTrue(groups["legacy-one"]["legacy"])
        self.assertEqual(sum(row["demo_duplicate"] for row in workspace["interviews"]), 2)
        self.assertEqual(self.call("POST", "/api/interviews/demo", {})["reused"], True)
        self.assertEqual(archive.read_bytes(), before)
        q = self.call("GET", "/api/interviews/one")["interview"]["review"]["questions"][0]
        practiced = self.call("POST", f'/api/interviews/one/questions/{q["question_id"]}/attempts',
                              {"advice_id": q["advice_id"], "response": "我会随机分组。"})
        q = practiced["interview"]["review"]["questions"][0]
        aid = self.new_application("新公司", team="新团队", job_description="另一份 JD")
        moved = self.call("PUT", "/api/interviews/one", {"application_id": aid})["interview"]
        self.assertEqual((moved["company"], moved["job_description"], moved["resume_context"]), ("新公司", "旧 JD", "旧简历"))
        self.assertEqual(moved["review"]["questions"][0], q)
        self.assertEqual(moved["transcript"], old["transcript"])
        self.assertNotIn("legacy-one", [app["id"] for app in self.call("GET", "/api/applications")["applications"]])
        self.new_round("legacy-two", "三面")
        self.call("DELETE", "/api/interviews/two")
        survivor = [app for app in self.call("GET", "/api/applications")["applications"] if app["id"] == "legacy-two"][0]
        self.assertEqual((survivor["round_count"], survivor["job_description"], survivor["legacy"]), (1, "旧 JD", False))

    def test_loading_old_unreviewed_demo_keeps_original_id_and_notes(self):
        sample = api.web_app.sample_reviewed_interview()
        self.store.replace_all([{**sample, "id": "old-demo", "review": None, "personal_notes": "用户的补充"}])
        loaded = self.call("POST", "/api/interviews/demo", {})
        self.assertTrue(loaded["reused"])
        record = loaded["interview"]
        self.assertEqual((record["id"], record["personal_notes"]), ("old-demo", "用户的补充"))
        self.assertTrue(record["review"]["questions"])
        self.assertEqual(len(self.call("GET", "/api/interviews")["interviews"]), 1)

    def legacy_sample(self, iid):
        sample = api.web_app.sample_reviewed_interview()
        archive = Path(__file__).parent / "fixtures" / "builtin_legacy_scores.json"
        sample["review"].update(json.loads(archive.read_text(encoding="utf-8")))  # shipped at 686064b
        return {**sample, "id": iid}

    def test_existing_demo_links_show_current_scores_without_losing_feedback_or_writing_on_read(self):
        record = self.legacy_sample("old-demo")
        record.update(personal_notes="我的复盘备注", outcome="passed")
        old = record["review"]
        self.assertTrue(all(d["score"] is None for s in old["skill_diagnosis"] for d in s["dimensions"]))
        trial = {"id": "trial", "response": "我会先定义报名率的分母。"}
        old["questions"][0].update(question_id="q-saved", advice_id="advice-saved", attempts=[trial])
        old["action_plan"][0].update(id="action-saved", done=True, acceptance_note="用户反馈", attempts=[trial])
        self.store.replace_all([record, self.legacy_sample("old-copy")])
        path = Path(self.store.path)
        snapshot = path.read_bytes()
        expected = api.web_app.sample_reviewed_interview()["review"]

        for iid in ("old-demo", "old-copy"):
            result = self.call("GET", "/api/interviews/" + iid)["interview"]
            for field in ("skill_diagnosis", "review_quality", "score_summary", "scored_by", "summary", "jd_coverage"):
                self.assertEqual(result["review"][field], expected[field])
        result = self.call("POST", "/api/interviews/demo", {})["interview"]
        self.assertEqual((result["id"], result["personal_notes"], result["outcome"]), ("old-demo", "我的复盘备注", "passed"))
        question, action = result["review"]["questions"][0], result["review"]["action_plan"][0]
        self.assertEqual((question["question_id"], question["advice_id"], question["attempts"]), ("q-saved", "advice-saved", [trial]))
        self.assertEqual((action["id"], action["acceptance_note"], action["done"], action["attempts"]),
                         ("action-saved", "用户反馈", True, [trial]))
        memory = self.call("GET", "/api/growth-memory")["memory"]
        self.assertEqual((memory["reviewed_interviews"], memory["demo_duplicate_count"]), (1, 1))
        self.assertEqual({row["skill_id"]: row["average_score"] for row in memory["skill_summary"]},
                         {s["skill_id"]: s["exact_score"] for s in expected["skill_diagnosis"]})
        self.assertEqual(snapshot, path.read_bytes())

    def test_custom_reviews_and_changed_or_cleared_source_keep_historical_scoring(self):
        records = [self.legacy_sample(iid) for iid in ("stale", "cleared", "edited", "other-job", "model", "scoring", "summary")]
        records[0]["review_stale"] = True
        records[1].update(transcript="", cleared_builtin_demo=True, transcript_cleared=True)
        records[2]["transcript"] += "\n补充回答。"
        records[3]["application_id"] = "custom-application"
        records[4]["review"]["scored_by"]["provider"] = "gemini"
        records[5]["review"]["skill_diagnosis"][1]["dimensions"][2]["rationale"] = "手动核对的评价"
        records[6]["review"]["summary"] = "自己改过的总结"
        self.store.replace_all(records)
        for record in records:
            with self.subTest(record["id"]):
                review = self.call("GET", "/api/interviews/" + record["id"])["interview"]["review"]
                for field in ("score_summary", "review_quality", "jd_coverage", "summary", "scored_by"):
                    self.assertEqual(review[field], record["review"][field])
                # The reader may locate an existing citation independently of score migration.
                self.assertEqual(len(review["skill_diagnosis"]), len(record["review"]["skill_diagnosis"]))
                for skill, old in zip(review["skill_diagnosis"], record["review"]["skill_diagnosis"]):
                    self.assertEqual({key: skill[key] for key in old}, old)

    def test_backup_cleanup_restore_and_empty_application_deletion(self):
        aid = self.new_application(team="增长", job_description="默认材料")
        empty = self.new_application(team="策略")
        entry = self.new_round(aid, "一面")
        sample = api.web_app.sample_reviewed_interview()
        demos = [self.store.create(sample) for _ in range(2)]
        self.store.save_review(demos[0]["id"], sample["review"])
        original = self.call("GET", "/api/export")
        backup = self.call("POST", "/api/backup", {}, 201)["backup"]
        self.call("DELETE", "/api/applications/" + aid, expected=409)
        self.call("POST", "/api/data/cleanup", {"target": "transcripts", "confirm": True})
        workspace = self.call("GET", "/api/interviews")
        self.assertEqual(sum(row["demo_duplicate"] for row in workspace["interviews"]), 1)
        self.assertEqual(self.call("POST", "/api/interviews/demo", {})["interview"]["transcript"], "")
        self.assertEqual(self.call("GET", "/api/interviews/" + entry["id"])["interview"]["job_description"], "默认材料")
        self.call("DELETE", "/api/interviews/" + entry["id"])
        for deleted in (aid, empty):
            self.call("DELETE", "/api/applications/" + deleted)
        expected = self.call("POST", "/api/backup/restore/" + backup["backup_id"], {"confirm": True})
        self.assertEqual(expected["counts"]["applications"], 2)
        restored = self.call("GET", "/api/export")
        for key in ("interviews", "applications"):
            self.assertEqual(restored[key], original[key])
        self.assertEqual(self.call("GET", "/api/recovery")["recovery"]["recovery_required"], False)

    def test_writes_for_one_position_do_not_lose_other_rounds(self):
        aid = self.new_application()
        with ThreadPoolExecutor(max_workers=4) as pool:
            records = list(pool.map(lambda i: self.new_round(aid, str(i)), range(8)))
        workspace = self.call("GET", "/api/interviews")
        self.assertEqual(workspace["applications"][0]["round_count"], 8)
        self.assertEqual({r["id"] for r in records}, {r["id"] for r in workspace["interviews"]})

    def test_restore_signed_old_backup_without_application_metadata(self):
        aid = self.new_application()
        legacy = {"company": "旧公司", "role": "产品经理", "id": "old-1", "transcript": "候选人：原始材料。"}
        backup = {"backup_version": "1.1", "backup_id": "old-signed", "interviews": [legacy],
                  "resumes": [], "research": [], "memory_overrides": {}}
        material = json.dumps(backup, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        backup["integrity"] = {"algorithm": "sha256", "digest": hashlib.sha256(material).hexdigest()}
        target = Path(self.contract.tmp.name) / "backups" / "old-signed.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(backup), encoding="utf-8")
        self.call("POST", "/api/backup/restore/old-signed", {"confirm": True})
        page = self.call("GET", "/api/interviews")
        self.assertEqual([g["id"] for g in page["applications"]], ["legacy-old-1"])
        self.assertTrue(page["applications"][0]["legacy"])
        self.assertNotIn(aid, [g["id"] for g in page["applications"]])
        self.assertEqual(self.call("GET", "/api/interviews/old-1")["interview"]["transcript"], legacy["transcript"])

    def test_failed_restore_keeps_existing_openings(self):
        aid = self.new_application(team="无面试的岗位")
        backup = self.call("POST", "/api/backup", {}, 201)["backup"]
        further = self.new_application(team="建于备份之后")
        with patch.object(self.contract.research, "replace_all", side_effect=[OSError("write failed"), None]):
            self.call("POST", "/api/backup/restore/" + backup["backup_id"], {"confirm": True}, 400)
        self.assertEqual({a["id"] for a in self.call("GET", "/api/applications")["applications"]}, {aid, further})

    def test_library_usability_matches_stats_and_ignores_cleared_excerpts(self):
        approved = {"status": "approved", "url": "https://www.xiaohongshu.com/explore/abc", "source_text": "实际引文" * 30}
        self.contract.research.replace_all([{**approved, "id": "usable"}, {**approved, "id": "cleared", "source_text": ""},
                                            {**approved, "id": "candidate", "status": "candidate"}])
        page = self.call("GET", "/api/research")
        self.assertEqual({r["id"]: r["usable"] for r in page["research"]},
                         {"usable": True, "cleared": False, "candidate": False})
        self.assertEqual(sum(r["usable"] for r in page["research"]), page["stats"]["usable"])

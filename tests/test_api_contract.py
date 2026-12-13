"""HTTP-level contract tests for the local single-user API."""

import io
import json
import os
import sys
import tempfile
import time
import threading
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "app"))

import web_app
from core.interview_store import InterviewStore
from core.interview_review import _normalise_review
from core.memory_override_store import MemoryOverrideStore
from core.research_store import ResearchStore
from core.resume_store import ResumeStore
from core.data_lifecycle import RECOVERY_MARKER_NAME, create_backup
from core.task_store import TaskRegistry
from core.research_grounding import build_search_queries


class ApiContractTests(unittest.TestCase):
    class ProbeHandler(web_app.AssistantHandler):
        """Call the production route methods without binding a socket."""

        def __init__(self, path, payload=None):
            self.path = path
            self.payload = payload
            self.responses = []

        def has_api_access(self):
            return True

        def require_write(self):
            return True

        def read_json_body(self):
            return self.payload

        def send_json(self, payload, status=200):
            self.responses.append((status, payload))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.interviews = InterviewStore(os.path.join(self.tmp.name, "interviews.json"))
        self.resumes = ResumeStore(os.path.join(self.tmp.name, "resumes.json"))
        self.research = ResearchStore(os.path.join(self.tmp.name, "research.json"))
        self.overrides = MemoryOverrideStore(os.path.join(self.tmp.name, "memory_overrides.json"))
        self.interview = self.interviews.create({
            "company": "示例公司",
            "role": "产品经理",
            "transcript": "面试记录：我负责拆解需求并推进上线。",
        })
        self.source = self.research.create({
            "title": "公开候选",
            "url": "https://www.xiaohongshu.com/explore/demo",
            "status": "candidate",
        })
        self.patches = [
            patch.object(web_app, "_request_buckets", {}),
            patch.object(web_app, "_request_buckets", {}),
            patch.object(web_app, "STORE", self.interviews),
            patch.object(web_app, "RESUME_STORE", self.resumes),
            patch.object(web_app, "RESEARCH_STORE", self.research),
            patch.object(web_app, "MEMORY_OVERRIDES", self.overrides),
            patch.object(web_app, "DATA_ROOT", self.tmp.name),
            patch.object(web_app, "TASKS", TaskRegistry(max_workers=1, max_attempts=2)),
            patch.dict(os.environ, {"APP_ACCESS_TOKEN": ""}, clear=False),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tmp.cleanup()

    def test_public_bind_requires_access_token_outside_demo_mode(self):
        with patch.object(web_app, "DEMO_MODE", False), patch.dict(os.environ, {"APP_ACCESS_TOKEN": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                web_app.validate_bind_security("0.0.0.0")

    def test_public_bind_is_allowed_with_token_or_demo_mode(self):
        with patch.object(web_app, "DEMO_MODE", False), patch.dict(os.environ, {"APP_ACCESS_TOKEN": "local-secret"}, clear=False):
            web_app.validate_bind_security("0.0.0.0")
        with patch.object(web_app, "DEMO_MODE", True), patch.dict(os.environ, {"APP_ACCESS_TOKEN": ""}, clear=False):
            web_app.validate_bind_security("0.0.0.0")

    def test_loopback_bind_does_not_require_access_token(self):
        with patch.object(web_app, "DEMO_MODE", False), patch.dict(os.environ, {"APP_ACCESS_TOKEN": ""}, clear=False):
            web_app.validate_bind_security("127.0.0.1")

    def request(self, method, path, payload=None):
        handler = self.ProbeHandler(path, payload)
        if method == "GET":
            web_app.AssistantHandler.do_GET(handler)
        elif method == "POST":
            web_app.AssistantHandler.do_POST(handler)
        elif method == "PATCH":
            web_app.AssistantHandler.do_PATCH(handler)
        elif method == "PUT":
            web_app.AssistantHandler.do_PUT(handler)
        else:
            raise AssertionError("unsupported test method")
        self.assertEqual(len(handler.responses), 1, path)
        return handler.responses[0]

    def _review_gaps(self, evidence, link=None, transcript=None, label="归因", strength=None):
        """Use the same save/review handlers as the workbench; only the model is stubbed."""
        if transcript is None:
            transcript = "\n".join("候选人：" + quote for quote in evidence)
        status, body = self.request("POST", "/api/interviews", {
            "company": "合成案例", "role": "产品经理", "transcript": transcript,
        })
        self.assertEqual(status, 201)
        interview_id = body["interview"]["id"]
        gaps = [{"title": label, "canonical_gap_id": "metrics_experiment__attribution", "evidence": q} for q in evidence]
        if link:
            gaps[-1]["same_issue_as"] = link
        strengths = [{"title": "方法", "evidence": strength}] if strength else []
        model = SimpleNamespace(complete=lambda prompt: json.dumps({"gaps": gaps, "strengths": strengths}, ensure_ascii=False))
        with patch.object(web_app, "build_model", return_value=model):
            status, body = self.request("POST", "/api/interviews/%s/review" % interview_id, {})
        self.assertEqual(status, 200, body)
        return interview_id

    def _memory_gap(self):
        status, body = self.request("GET", "/api/growth-memory")
        self.assertEqual(status, 200)
        return body["memory"]["recurring_gaps"][0]

    def test_gap_count_keeps_two_quotes_in_one_interview(self):
        quotes = ["我对比上线前后的点击率。", "我看活动整体报名人数增长了。"]
        iid = self._review_gaps(quotes)
        gap = self._memory_gap()
        self.assertEqual((gap["status"], gap["interview_count"], gap["occurrences"]), ("single", 1, 2))
        self.assertEqual([(s["interview_id"], s["evidence"]) for s in gap["sources"]], [(iid, q) for q in quotes])

    def test_gap_confirms_same_reason_across_distinct_answers(self):
        before = "上线前点击率低，上线后高了，因此改版有效。"
        after = "次留从百分之十三涨到了十五，我认为就是这个策略的效果。"
        first = self._review_gaps([before])
        reason = "两次都把上线前后的指标差直接归因为策略，缺少对照。"
        second = self._review_gaps([after], {"interview_id": first, "evidence": before, "reason": reason})
        gap = self._memory_gap()
        self.assertEqual((gap["status"], gap["interview_count"], gap["verified_occurrences"]), ("recurring", 2, 2))
        self.assertEqual(gap["repeat_reason"], reason)
        self.assertEqual([(s["interview_id"], s["evidence"]) for s in gap["repeated_sources"]], [(first, before), (second, after)])

    def test_repeated_first_answer_formula_keeps_the_later_correction_separate(self):
        title = "报名转化率具体怎么算？"
        rows = []
        cases = [
            (title, "我用报名人数除以页面访问次数。"),
            (title, "我用提交报名的用户数除以总浏览量。"),
            (title, "我用七天内成功报名的去重用户数，除以打开活动页的去重用户数。"),
            ("每次页面访问带来多少报名？", "我用报名人数除以总浏览量。"),
            (title, "不能用报名人数除以总浏览量。"),
            (title, "我用报名人数除以页面访问次数。"),
        ]
        for i, (opening, quote) in enumerate(cases, 1):
            transcript = f"面试官：{opening}\n候选人：{quote}"
            if i == 6:
                transcript += "\n面试官追问：为什么？\n候选人：这里衡量的是每次访问的产出。"
            code, result = self.request("POST", "/api/interviews", {"company": "示例", "role": "增长产品",
                                        "date": f"2026-05-0{i}", "transcript": transcript})
            self.assertEqual(code, 201)
            row = result["interview"]
            # Deliberately omit the definition gap on the second wrong answer.
            row["review"] = {"questions": [{"question": opening, "evidence": quote}],
                             "gaps": [{"canonical_gap_id": "metrics_experiment__definition",
                                       "title": "指标口径", "evidence": quote}] if i == 1 else []}
            rows.append(row)
        self.interviews.replace_all(rows)
        gap = self._memory_gap()
        self.assertEqual((gap["status"], gap["interview_count"], gap["occurrences"]), ("recurring", 2, 2))
        self.assertEqual([(s["interview_id"], s["evidence"], s["stage"], s["line"]) for s in gap["repeated_sources"]],
                         [(row["id"], cases[i][1], "first_answer", 2) for i, row in enumerate(rows[:2])])
        self.assertTrue(all(s["question_id"] for s in gap["repeated_sources"]))
        self.assertFalse(self.request("GET", "/api/interviews/" + rows[1]["id"])[1]["interview"]["review"]["gaps"])
        compared = {"before": {"source_id": rows[1]["id"] + ":Q1", "line": 2},
                    "after": {"source_id": rows[2]["id"] + ":Q1", "line": 2},
                    "title": "报名率分母", "interpretation": "第三场首答明确给出七天内去重用户分母。",
                    "next_step": "交代重复访问的用户怎么计入分母。"}
        model = SimpleNamespace(complete=lambda _: json.dumps({"answer_comparisons": [compared]}))
        with patch.object(web_app, "build_model", return_value=model):
            code, response = self.request("POST", "/api/growth-report", {})
        self.assertEqual(code, 200, response)
        pattern, = response["report"]["recurring_patterns"]
        self.assertEqual((pattern["confirmation_source"], pattern["sources"]), ("checked_formula", gap["repeated_sources"]))
        after = response["report"]["answer_comparisons"][0]["sources"][-1]
        self.assertEqual((after["interview_id"], after["cited_line"]), (rows[2]["id"], 2))
        rows[0]["review"]["gaps"] = []
        self.interviews.replace_all(rows)
        self.assertFalse(self.request("GET", "/api/growth-memory")[1]["memory"]["recurring_gaps"])

    def test_measurement_limits_stay_comparison_leads_even_when_model_claims_recurrence(self):
        reason = "两次都缺少业务结果量化。"
        cases = [
            ("那周只核实了提醒送没送对，我手里没有证据说多带来了多少报名。", "这四个人做完了任务，说不了线上次日留存涨了多少。", False),
            ("长期退订损失这一周看不到。", "超过八周的续费现在看不到。", False),
            ("长期退订损失这一周看不到。", "我们不知道后者会损失多少后续报名，今天只能给这两个数。", False),
            ("本周的数据不足以判断转化提升。", "说不了线上次日留存涨了多少。", True),
        ]
        for before, after, explicit in cases:
            with self.subTest(before=before, explicit=explicit):
                self.interviews.replace_all([])
                if explicit:
                    before = "当时忘了设置对照组，" + before
                    after = "其实能做对照，但我漏做了。" + after
                first = self._review_gaps([before])
                second = self._review_gaps([after], {"interview_id": first, "evidence": before, "reason": reason})
                gap = self._memory_gap()
                self.assertEqual(gap["status"], "recurring" if explicit else "compare")
                pattern = {"gap_key": gap["gap_key"], "common_reason": reason,
                           "sources": [{"interview_id": first, "evidence": before}, {"interview_id": second, "evidence": after}]}
                model = SimpleNamespace(complete=lambda _: json.dumps({"recurring_patterns": [pattern]}))
                with patch.object(web_app, "build_model", return_value=model):
                    code, data = self.request("POST", "/api/growth-report", {})
                self.assertEqual(code, 200, data)
                self.assertEqual(len(data["report"]["recurring_patterns"]), int(explicit))

    def test_shared_tag_with_different_reasons_is_only_a_comparison(self):
        self._review_gaps(["只比较上线前后的留存差。"])
        self._review_gaps(["我用当月活跃人数做了日转化率的分母。"])
        gap = self._memory_gap()
        self.assertEqual((gap["status"], gap["interview_count"], gap["verified_occurrences"]), ("compare", 2, 2))
        self.assertFalse(gap["comparisons"])

    def test_unverifiable_and_interviewer_quotes_cannot_confirm_a_pattern(self):
        before = "你是否考虑过设置对照组？"
        reply = "我做了对照实验。"
        first = self._review_gaps([before], transcript="面试官：" + before + "\n候选人：" + reply, strength=reply)
        self._review_gaps(["这句话没有出现在原文里。"], {"interview_id": first, "evidence": before, "reason": "缺少对照。"},
                          transcript="候选人：" + reply, strength=reply)
        gap = self._memory_gap()
        self.assertEqual((gap["status"], gap["interview_count"], gap["verified_occurrences"]), ("insufficient_evidence", 2, 0))
        self.assertFalse(gap["comparisons"])
        self.assertFalse(any(s["evidence"] for s in gap["sources"]))

    def test_repeated_annotation_counts_one_occurrence_and_ambiguous_turns_stay_unverified(self):
        quote = "我只比较了两周的日活变化。"
        unknown = "不确定说话人是谁。"
        repeated = "我还看了周留存。"
        transcript = "\n".join(["候选人：" + quote, unknown, "候选人：" + repeated, "面试官：然后呢？", "候选人：" + repeated])
        self._review_gaps([quote, quote, unknown, repeated], transcript=transcript)
        gap = self._memory_gap()
        self.assertEqual((gap["interview_count"], gap["occurrences"], gap["verified_occurrences"]), (1, 3, 1))
        self.assertEqual([s["evidence"] for s in gap["sources"]], [quote, "", ""])
        self.assertEqual([s["unverified_excerpt"] for s in gap["sources"][1:]], [unknown, repeated])

    def test_read_contracts_expose_structured_memory_and_retention(self):
        for path, required in (
            ("/api/interviews", {"ok", "interviews"}),
            ("/api/research", {"ok", "research", "stats"}),
            ("/api/operations", {"ok", "events", "summary"}),
            ("/api/growth-memory", {"ok", "memory"}),
            ("/api/growth-memory/replay", {"ok", "memory", "replay"}),
            ("/api/memory/overrides/audit", {"ok", "events"}),
            ("/api/data/retention", {"ok", "policy"}),
            ("/api/export", {"ok", "export_version", "interviews", "resumes", "research", "memory_overrides", "memory_override_events"}),
            ("/api/recovery", {"ok", "recovery"}),
        ):
            status, body = self.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertTrue(required.issubset(body), path)
        status, body = self.request("GET", "/api/data/retention")
        self.assertEqual(status, 200)
        self.assertIn("automatic", body["policy"])
        self.assertFalse(body["policy"]["automatic"])

    def test_demo_interview_route_creates_a_complete_reviewed_record(self):
        status, body = self.request("POST", "/api/interviews/demo", {})
        self.assertEqual(status, 201)
        self.assertTrue(body["ok"])
        self.assertIn("review", body["interview"])
        self.assertEqual(body["interview"]["review"]["schema_version"], "2.2")
        review = body["interview"]["review"]
        lines = body["interview"]["transcript"].splitlines()
        by_skill = {skill["skill_id"]: skill for skill in review["skill_diagnosis"]}
        self.assertEqual(len(by_skill), 6)
        for skill in by_skill.values():
            observed = [d for d in skill["dimensions"] if d["status"] == "observed"]
            self.assertTrue(observed, skill["skill_id"])
            weight = sum(d["weight"] for d in observed)
            self.assertEqual(skill["evidence_coverage"], weight / 100)
            self.assertEqual(skill["exact_score"], round(sum(d["score"] * d["weight"] for d in observed) / weight, 1))
            for dim in skill["dimensions"]:
                self.assertTrue(dim["rationale"])
                if dim["status"] == "missing":
                    self.assertIsNone(dim["score"])
                    self.assertNotIn("evidence_source", dim)
                else:
                    source = dim["evidence_source"]
                    self.assertEqual(source["role"], "note")
                    self.assertEqual(dim["evidence"], source["quote"])
                    self.assertIn(source["quote"], lines[source["line"] - 1])
        collab = {d["id"]: d for d in by_skill["execution_collaboration"]["dimensions"]}
        self.assertEqual(collab["resource_tradeoff"]["evidence_source"]["line"], 4)
        self.assertEqual(collab["alignment"]["status"], "missing")
        self.assertEqual(review["score_summary"]["coach_score"], round(sum(s["exact_score"] for s in by_skill.values()) / 6 * 20))
        self.assertEqual([row["status"] for row in review["jd_coverage"]], ["partial", "partial"])
        self.assertEqual(review["scored_by"]["provider"], "demo_fixture")

        self.assertFalse(body["reused"])
        status, reopened = self.request("POST", "/api/interviews/demo", {})
        self.assertEqual((status, reopened["reused"], reopened["interview"]["id"]), (200, True, body["interview"]["id"]))

    def _add_two_reviewed_interviews(self):
        for date in ("2026-05-01", "2026-05-02"):
            status, data = self.request("POST", "/api/interviews", {
                "company": "合成测试公司", "role": "产品经理", "date": date,
                "transcript": "面试官：怎么验证效果？\n候选人：我会看报名率。",
            })
            self.assertEqual(status, 201)
            iid = data["interview"]["id"]
            result = {"questions": [{"question": "怎么验证效果？", "evidence": "我会看报名率。"}]}
            with patch.object(web_app, "build_model", return_value=SimpleNamespace(complete=lambda _: json.dumps(result))):
                self.assertEqual(self.request("POST", "/api/interviews/" + iid + "/review", {})[0], 200)

    def test_duplicate_demo_archive_is_readable_but_counted_once_in_memory_and_report(self):
        sample = web_app.sample_reviewed_interview()
        unreviewed = self.interviews.create(sample)
        reviewed = self.interviews.create(sample)
        self.interviews.save_review(reviewed["id"], sample["review"])
        duplicate = self.interviews.create(sample)
        self.interviews.save_review(duplicate["id"], sample["review"])
        archive = Path(self.interviews.path)
        snapshot = archive.read_bytes()
        status, reopened = self.request("POST", "/api/interviews/demo", {})
        self.assertEqual((status, reopened["interview"]["id"]), (200, reviewed["id"]))
        status, data = self.request("GET", "/api/interviews")
        self.assertEqual(status, 200)
        excluded = {item["id"] for item in data["interviews"] if item["demo_duplicate"]}
        self.assertEqual(excluded, {unreviewed["id"], duplicate["id"]})
        for iid in excluded:
            self.assertEqual(self.request("GET", "/api/interviews/" + iid)[0], 200)
        status, data = self.request("GET", "/api/growth-memory?scope=practice")
        memory = data["memory"]
        self.assertEqual((status, memory["total_interviews"], memory["reviewed_interviews"], memory["demo_duplicate_count"]),
                         (200, 1, 1, 2))
        self.assertEqual([r["id"] for r in memory["timeline"]], [reviewed["id"]])
        self.assertEqual({r["source_interview_id"] for r in memory["recent_validations"]}, {reviewed["id"]})
        with patch.object(web_app, "build_model") as provider:
            status, data = self.request("POST", "/api/growth-report", {})
            self.assertEqual((status, data["code"]), (400, "insufficient_reviews"))
            provider.assert_not_called()
        self.assertEqual(snapshot, archive.read_bytes())

        # A new transcript at the same employer, position, round and date is independent.
        other = self.interviews.create({**sample, "transcript": "面试官：怎么测量？\n候选人：我会通过对照实验测量。"})
        self.interviews.save_review(other["id"], {"summary": "另一次面试。"})
        # A reviewed personal round and a reviewed demo cannot unlock each other.
        with patch.object(web_app, "build_model") as model:
            for request in ({}, {"scope": "personal"}, {"scope": "practice"}):
                status, data = self.request("POST", "/api/growth-report", request)
                self.assertEqual((status, data["code"]), (400, "insufficient_reviews"))
            model.assert_not_called()
        memory = self.request("GET", "/api/growth-memory")[1]["memory"]
        self.assertEqual(memory["scope"], "personal")
        self.assertEqual([r["id"] for r in memory["timeline"]], [other["id"]])

    def test_growth_scopes_isolate_cross_company_reports_memory_actions_and_labels(self):
        from core.practice_cases import practice_catalog
        tag = "metrics_experiment__attribution"
        groups = {"practice": [], "personal": []}
        for index, key in enumerate(("a-growth-r1", "b-growth-r1")):
            case = practice_catalog()[key]
            for scope in groups:
                answer = f"我会用同期对照组核实增量{scope}{index}。"
                material = {**case, "transcript": f"面试官：你如何判断增量？\n候选人：{answer}"}
                if scope == "practice":
                    material["practice_case_id"] = key
                else:
                    material["company"] = "个人公司" + str(index)
                code, created = self.request("POST", "/api/interviews", material)
                self.assertEqual(code, 201, created)
                iid = created["interview"]["id"]
                groups[scope].append(iid)
                self.interviews.save_review(iid, {"summary": answer,
                    "questions": [{"question": "你如何判断增量？", "evidence": answer}],
                    "action_plan": [{"action": scope + "练习", "priority": "高"}],
                    "gaps": [{"canonical_gap_id": tag, "title": "验证增量", "evidence": answer}]})
        for scope in ("practice", "personal"):
            code, _ = self.request("PUT", f"/api/memory/gaps/{tag}?scope={scope}", {"title": scope + "标签"})
            self.assertEqual(code, 200)
        for scope in ("personal", "practice"):
            with self.subTest(scope=scope):
                _, result = self.request("GET", "/api/growth-memory/replay?scope=" + scope)
                memory = result["memory"]
                self.assertEqual((scope, 2), (memory["scope"], memory["reviewed_interviews"]))
                self.assertEqual(set(groups[scope]), {r["interview_id"] for r in result["replay"]["inputs"]})
                self.assertEqual([r["title"] for r in result["override_events"]], [scope + "标签"])
                model = Mock()
                model.complete.return_value = "{}"
                with patch.object(web_app, "build_model", return_value=model):
                    status, data = self.request("POST", "/api/growth-report", {} if scope == "personal" else {"scope": scope})
                self.assertEqual(status, 200, data)
                self.assertEqual(data["report"]["scope"], scope)
                self.assertEqual({r["source_interview_id"] for r in data["report"]["priority_training"]}, set(groups[scope]))
                prompt = model.complete.call_args.args[0]
                other = "practice" if scope == "personal" else "personal"
                for iid in groups[other]:
                    self.assertNotIn(iid, prompt)
                    self.assertNotIn(iid, json.dumps(data["report"]))
                self.assertNotIn(other + "标签", prompt)
                sent = json.loads(prompt.split("Reviewed interview records:\n")[1])
                self.assertEqual({r["interview_id"] for r in sent}, set(groups[scope]))
        self.assertEqual(self.request("GET", "/api/growth-memory?scope=combined")[0], 400)
        self.assertEqual(self.request("POST", "/api/growth-report", {"scope": "combined"})[0], 400)

    def test_explicitly_synthetic_legacy_material_stays_in_practice_after_edit(self):
        from core.practice_cases import practice_catalog
        case = {"company": "实验室（合成示例）", "role": "产品经理", "job_description": "合成练习岗位。负责实验设计。",
                "transcript": "面试官：你如何判断增量？\n候选人：我会用同期对照组核实增量。"}
        iid = self.interviews.create(case)["id"]
        other = self.interviews.create({**case, "job_description": "负责正式岗位的实验设计。"})["id"]
        self.assertEqual(self.interviews.get(iid)["material_source"], "practice")
        self.assertNotEqual(self.interviews.get(other).get("material_source"), "practice")
        self.interviews.update(iid, {"job_description": "补充了指标设计任务。"})
        self.assertEqual(self.interviews.get(iid)["material_source"], "practice")
        catalog_id = self.interviews.create(practice_catalog()["a-growth-r1"])["id"]
        self.interviews.clear_transcripts()
        self.assertEqual(self.interviews.get(catalog_id)["practice_case_id"], "a-growth-r1")
        self.assertEqual(self.interviews.get(catalog_id)["material_source"], "practice")
        self.assertEqual(self.interviews.get(iid)["material_source"], "practice")

    def test_archived_training_labels_rebuilt_on_interview_memory_and_report_routes(self):
        tag = "metrics_experiment__attribution"
        quotes = ["我只看了报名总量。", "我直接用全站访问量。"]
        records = []
        for index, quote in enumerate(quotes, start=1):
            record = self.interviews.create({
                "date": f"2026-05-0{index}", "company": "合成公司", "role": "产品经理",
                "transcript": "面试官：怎么排除活动影响？\n候选人：" + quote,
            })
            record["review"] = {
                "skill_diagnosis": [{"skill_id": "metrics_experiment", "evidence": quote, "exact_score": 5-index}],
                "gaps": [{"canonical_gap_id": tag, "title": "归因", "evidence": quote}],
            }
            records.append(record)
        source, target = records
        action = "首答中说明如何排除活动影响"
        source["review"]["action_plan"] = [{
            "id": "a1", "action": action, "source_skill_ids": ["metrics_experiment"], "source_gap_ids": [tag],
            "validation": {"status": "partially"},
        }]
        target["review"]["gaps"][0]["same_issue_as"] = {
            "interview_id": source["id"], "evidence": quotes[0], "reason": "两次都没有核对活动期的对照组。",
        }
        self.interviews.replace_all(records)
        status, data = self.request("GET", "/api/interviews/" + source["id"])
        self.assertEqual(status, 200)
        single = data["interview"]["review"]["action_plan"][0]["validation"]
        self.assertEqual((single["status"], single["interview_id"]), ("recurring", target["id"]))
        self.assertEqual((single["source_evidence"], single["evidence"]), tuple(quotes))
        status, data = self.request("GET", "/api/growth-memory")
        self.assertEqual(status, 200)
        memory_row = data["memory"]["recent_validations"][0]
        self.assertEqual((memory_row["status"], memory_row["action"]), ("recurring", action))
        with patch.object(web_app, "build_model", return_value=SimpleNamespace(complete=lambda _: "{}")):
            status, data = self.request("POST", "/api/growth-report", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["report"]["recent_validations"][0], memory_row)
        self.assertEqual(data["report"]["validation_summary"]["recurring"], 1)
        other_question = "你会怎么定义报名率？"
        source["transcript"] += "\n面试官：" + other_question + "\n候选人：我数报名的用户。"
        source["review"]["questions"] = [{"question": other_question}]
        source["review"]["action_plan"][0]["source_question"] = other_question
        self.interviews.replace_all(records)
        self.assertEqual(self.request("GET", "/api/interviews/" + source["id"])[1]["interview"]["review"]
                         ["action_plan"][0]["validation"]["status"], "pending")
        source["review"]["action_plan"][0].pop("source_question")
        target["review"]["gaps"][0]["same_issue_as"]["evidence"] = "另一场的引文。"
        self.interviews.replace_all(records)
        status, data = self.request("GET", "/api/interviews/" + source["id"])
        self.assertEqual(status, 200)
        self.assertEqual(data["interview"]["review"]["action_plan"][0]["validation"]["status"], "inconclusive")

    def test_report_compares_only_cited_shared_dimensions_and_keeps_sparse_scores_local(self):
        records = []
        question = "报名转化率怎样定义？"
        for day, answer, score in [(1, "我先统计报名人数。", 2), (2, "报名人数除以本周去重访问人数。", 5)]:
            material = f"面试官：{question}\n候选人：{answer}"
            record = self.interviews.create({"company": f"公司{day}", "role": "PM", "transcript": material,
                                             "date": f"2026-04-0{day}"})
            record["review"] = _normalise_review({"questions": [{"question": question}],
                "skill_diagnosis": [{"skill_id": "metrics_experiment", "dimensions": [
                    {"id": "definition", "score": score, "status": "observed", "evidence": answer}]}]},
                transcript=material, scored_by={"provider": "fixture", "model": "mock", "prompt_version": "v1", "rubric_version": "r1"})
            self.assertIsNone(record["review"]["score_summary"]["coach_score"])
            records.append(record)
        self.interviews.replace_all(records)
        with patch.object(web_app, "build_model", return_value=SimpleNamespace(complete=lambda _: "{}")):
            status, data = self.request("POST", "/api/growth-report", {})
            self.assertEqual(status, 200)
            signal, = data["report"]["growth_signals"]
            pair, = signal["compared_dimensions"]
            self.assertEqual([(pair[s]["score"], pair[s]["line"]) for s in ("before", "after")], [(2, 2), (5, 2)])
            self.assertEqual([s["interview_id"] for s in signal["sources"]], [r["id"] for r in records])
            skills = records[0]["review"]["skill_diagnosis"]
            dims = next(s["dimensions"] for s in skills if s["skill_id"] == "metrics_experiment")
            next(d for d in dims if d["id"] == "definition")["status"] = "unverified"
            self.interviews.replace_all(records)
            status, data = self.request("POST", "/api/growth-report", {})
            self.assertEqual((status, data["report"]["growth_signals"]), (200, []))

    def test_old_scores_only_recover_unambiguous_answer_citations_on_read(self):
        path = Path(self.interviews.path)
        question, answer, repeated = "请解释观察周期。", "按首次访问用户分组。", "只看七天数据。"
        transcript = f"面试官：{question}\n候选人：{answer}{repeated}\n候选人：{repeated}"
        rows = [
            {"score": 3, "status": "observed", "evidence": answer, "rationale": "明确了分组单位。"},
            {"score": 2, "status": "observed", "evidence": repeated},
            {"score": 3, "status": "observed", "evidence": question},
            {"score": None, "status": "missing", "evidence": answer},
            {"score": 2, "status": "unverified", "evidence": answer},
        ]
        skill = {"skill_id": "metrics_experiment", "score": 3, "evidence": answer, "dimensions": rows}
        for flags in ({}, {"review_stale": True}, {"transcript_cleared": True}):
            with self.subTest(flags=flags):
                record = {**self.interview, "transcript": transcript, "review": {"skill_diagnosis": [skill]}, **flags}
                path.write_text(json.dumps([record], ensure_ascii=False), encoding="utf-8")
                saved = path.read_bytes()
                status, data = self.request("GET", "/api/interviews/" + record["id"])
                self.assertEqual(status, 200)
                restored = data["interview"]["review"]["skill_diagnosis"][0]
                expected = None if flags else {"line": 2, "role": "candidate", "quote": answer}
                self.assertEqual(restored.get("evidence_source"), expected)
                for i, row in enumerate(restored["dimensions"]):
                    self.assertEqual(row.get("evidence_source"), expected if i == 0 else None)
                    self.assertEqual({k: v for k, v in row.items() if k != "evidence_source"}, rows[i])
                self.assertEqual(path.read_bytes(), saved)

    def test_old_review_reads_only_earlier_rounds_even_on_regeneration(self):
        days = ("2026-03-01", "2026-03-02", "2026-03-02", "2026-04-09", "")
        records = []
        tag = "metrics_experiment__attribution"
        for index, day in enumerate(days):
            quote = f"这是对应第{index}场的候选人回答。"
            row = self.interviews.create({"company": f"案例{index}", "role": "产品经理", "date": day,
                                          "transcript": "面试官：如何判断？\n候选人：" + quote})
            row["date"] = day
            row["review"] = {"questions": [{"question": "如何判断？", "evidence": quote}],
                             "gaps": [{"title": "归因", "canonical_gap_id": tag, "evidence": quote}]}
            records.append(row)
        self.interviews.replace_all(records)
        model = Mock()
        model.complete.return_value = json.dumps({"summary": "重评", "questions": [{"question": "如何判断？"}]})
        with patch.object(web_app, "build_model", return_value=model):
            for row, expected in ((records[1], [records[0]["id"]]), (records[1], [records[0]["id"]]),
                                  (records[0], []), (records[-1], [])):
                status, result = self.request("POST", "/api/interviews/" + row["id"] + "/review", {})
                self.assertEqual(status, 200, result)
                memory = json.loads(model.complete.call_args_list[0].args[0].rsplit("evidence for this interview):\n", 1)[1])
                model.reset_mock()
                self.assertEqual(memory["reviewed_interviews"], len(expected))
                self.assertEqual([r["interview_id"] for r in memory["related_history"]], expected)
                for other in records:
                    if other["id"] not in expected:
                        self.assertNotIn(other["id"], str(memory))
        self.assertEqual(self.request("GET", "/api/growth-memory")[1]["memory"]["reviewed_interviews"], len(records))

    def test_practice_and_personal_reviews_retrieve_separate_histories(self):
        from core.practice_cases import practice_catalog
        from core.demo_interview import sample_interview
        case = practice_catalog()["a-growth-r1"]
        practice = self.interviews.create(case)  # Legacy exact copy, before practice_case_id existed.
        personal = self.interviews.create({"company": case["company"], "role": case["role"], "date": case["date"],
                                           "transcript": "面试官：你会如何决策？\n候选人：根据访谈与转化率的变化。"})
        demonstration = self.interviews.create(sample_interview())
        for row in (practice, personal, demonstration):
            self.interviews.save_review(row["id"], {"summary": "已归档"})
        second = practice_catalog()["a-growth-r2"]
        practice_target = self.interviews.create({**second, "practice_case_id": second["id"]})
        personal_target = self.interviews.create({"company": "新公司", "role": "新岗位", "date": second["date"],
                                                  "transcript": "面试官：你怎么评估影响？\n候选人：先确定观察周期。"})
        model = Mock()
        model.complete.return_value = "{}"
        for row, expected in ((practice_target, 2), (personal_target, 1)):
            with patch.object(web_app, "build_model", return_value=model):
                status, data = self.request("POST", "/api/interviews/" + row["id"] + "/review", {})
            self.assertEqual(status, 200, data)
            memory = json.loads(model.complete.call_args_list[0].args[0].rsplit("evidence for this interview):\n", 1)[1])
            model.reset_mock()
            self.assertEqual(memory["reviewed_interviews"], expected)

    def test_action_checks_follow_exact_training_across_roles_and_preserve_answer_stage(self):
        opening, original = "怎样判断活动提升？", "我比较了上线前后的报名人数。"
        exercise = "首答给出同期可比对照组"
        early = self.interviews.create({"company": "甲公司", "role": "运营产品经理", "date": "2026-01-01",
                                        "transcript": f"面试官：{opening}\n候选人：{original}"})
        def generate(row, response):
            model = Mock()
            model.complete.side_effect = response
            with patch.object(web_app, "build_model", return_value=model):
                code, data = self.request("POST", "/api/interviews/" + row["id"] + "/review", {})
            self.assertEqual(code, 200, data)
            return data["interview"]["review"]
        def q(title, quote):
            return {"question": title, "evidence": quote, "assessment": "说明了自己的判断方法。", "skills": ["metrics_experiment"]}
        generate(early, lambda _: json.dumps({
            "questions": [q(opening, original)], "action_plan": [{"action": exercise, "source_question": opening,
            "evidence": original, "success_criteria": ["说明如何选取同期对照组"], "source_skill_ids": ["metrics_experiment"]}]}))

        def validation():
            return self.request("GET", "/api/interviews/" + early["id"])[1]["interview"]["review"]["action_plan"][0]["validation"]

        def later(day, title, first, probe="", supplement="", observed="", wrong_title=False):
            material = f"面试官：{title}\n候选人：{first}"
            if probe:
                material += f"\n面试官追问：{probe}\n候选人：{supplement}"
            row = self.interviews.create({"company": "乙公司", "role": "搜索策略经理", "date": day, "transcript": material})
            def answer(prompt):
                memory = json.loads(prompt.rsplit("evidence for this interview):\n", 1)[1])
                target, = memory["action_targets"]
                self.assertEqual(target["action"], exercise)
                self.assertEqual(target["source"]["quote"], original)
                return json.dumps({"questions": [q(title, first)], "action_checks": [{
                    "target_key": target["target_key"], "question": "另一个问题？" if wrong_title else title,
                    "evidence": observed, "result": "demonstrated",
                    "reason": "明确选择同期随机留出的用户进行比较。",
                }] if observed else []})
            return row, generate(row, answer)

        later("2026-01-02", "如何定义报名率？", "我先确认时间窗口和分母。")
        self.assertEqual(validation()["status"], "pending")
        cue = "那怎样排除活动期间的干扰？"
        match = "我用同期随机留出的一组用户作比较。"
        prompted, _ = later("2026-01-03", "推荐改版有用吗？", "我看当周的报名数。", cue, match, match)
        result = validation()
        self.assertEqual((result["interview_id"], result["stage"], result["line"], result["status"]),
                         (prompted["id"], "supplement", 4, "inconclusive"))
        upcoming, _ = later("2026-02-03", "如何检验推送策略的增量？", match, observed=match)
        result = validation()
        self.assertEqual((result["interview_id"], result["stage"], result["line"], result["status"], result["source_evidence"]),
                         (upcoming["id"], "first_answer", 2, "supported", original))
        _, invalid = later("2026-02-04", "检验推送效果用什么方法？", match, observed=match, wrong_title=True)
        self.assertFalse(invalid["action_checks"])
        _, invalid = later("2026-02-05", "你会比较同期随机留出的用户吗？", "我先看以前的数据。",
                           observed="同期随机留出的用户")
        self.assertFalse(invalid["action_checks"])
        self.assertEqual(validation()["interview_id"], upcoming["id"])
        # Changed criteria keep the user's action id but invalidate its prior observation.
        rows = self.interviews.records()
        next(row for row in rows if row["id"] == early["id"])["review"]["action_plan"][0]["success_criteria"] = ["列出样本量估算"]
        self.interviews.replace_all(rows)
        self.assertEqual(validation()["status"], "pending")

    def test_growth_report_route_reaches_provider_and_classifies_errors(self):
        self._add_two_reviewed_interviews()
        path = "/api/growth-report"
        model = Mock()
        model.complete.return_value = '{"summary":"两场面试的合成报告"}'
        with patch.object(web_app, "build_model", return_value=model):
            status, result = self.request("POST", path, {})
            self.assertEqual(status, 200)
            self.assertEqual(result["memory"]["reviewed_interviews"], 2)
            model.complete.assert_called_once()
            model.complete.return_value = "invalid json"
            status, result = self.request("POST", path, {})
            self.assertEqual((status, result["code"]), (502, "model_service_error"))
            model.complete.side_effect = TimeoutError()
            status, result = self.request("POST", path, {})
            self.assertEqual((status, result["code"]), (502, "model_service_error"))
            with patch.object(web_app, "build_candidate_memory", side_effect=RuntimeError()):
                status, result = self.request("POST", path, {})
                self.assertEqual((status, result["code"]), (500, "internal_error"))
        with patch.dict(os.environ, {}, clear=True):
            status, result = self.request("POST", path, {})
            self.assertEqual((status, result["code"]), (503, "model_not_configured"))

    def test_confirmed_gemini_location_error_in_review_task_and_report(self):
        self._add_two_reviewed_interviews()
        path = "/api/interviews/" + self.interview["id"] + "/review"
        url = "https://generativelanguage.googleapis.com/v1beta/openai"
        message = "Gemini 未向当前请求所在地区提供这项服务。"
        upstream = {"error": {"status": "FAILED_PRECONDITION", "message": "User location is not supported for the API use.",
                              "details": ["private diagnostic should never reach the page"]}}

        def response(body):
            def reject(request, **_):
                raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, io.BytesIO(json.dumps(body).encode()))
            return reject

        with patch.dict(os.environ, {"GEMINI_API_KEY": "synthetic-key", "GEMINI_OPENAI_BASE_URL": url,
                                     "MODEL_FALLBACK_ORDER": "gemini"}):
            with patch("urllib.request.urlopen", side_effect=response([upstream])):
                status, body = self.request("POST", path, {"async": True})
                self.assertEqual(status, 202)
                task_id = body["task"]["id"]
                for _ in range(100):
                    _, snapshot = self.request("GET", "/api/tasks/" + task_id)
                    if snapshot["task"]["status"] == "failed":
                        break
                    time.sleep(0.01)
                self.assertEqual((snapshot["task"]["status"], snapshot["task"]["error"]), ("failed", message))
                self.assertEqual(self.request("POST", path, {}), (502, {"ok": False, "error": message}))
            with patch("urllib.request.urlopen", side_effect=response(upstream)):
                status, error = self.request("POST", "/api/growth-report", {})
                self.assertEqual((status, error["code"], error["error"]), (502, "model_service_error", message))
            for body in ({"error": {"status": "FAILED_PRECONDITION", "message": "An unrelated precondition"}},
                         {"error": {"status": "INVALID_ARGUMENT", "message": upstream["error"]["message"]}}):
                with patch("urllib.request.urlopen", side_effect=response(body)):
                    status, error = self.request("POST", "/api/growth-report", {})
                    self.assertEqual((status, error["code"]), (502, "model_service_error"))
                    self.assertNotIn("地区", error["error"])

    def test_growth_report_prioritises_actions_across_the_full_backlog(self):
        latest_id = None
        for i in range(1, 6):
            quote = "我用报名人数除以访问量。"
            status, data = self.request("POST", "/api/interviews", {
                "company": "合成公司", "role": "产品经理", "round_name": "第%d场" % i,
                "date": "2026-05-0%d" % i, "transcript": "面试官：如何定义转化率？\n候选人：" + quote,
            })
            self.assertEqual(status, 201)
            latest_id = data["interview"]["id"]
            actions = [
                {"action": "第%d场 · 复述问题" % i, "priority": "低"},
                {"action": "第%d场 · 对齐指标分母" % i, "priority": "高" if i == 5 else "低",
                 "success_criteria": ["分子分母均为去重用户数"]},
            ]
            review = {"action_plan": actions, "questions": [{"question": "如何定义转化率？", "evidence": quote}]}
            with patch.object(web_app, "build_model", return_value=SimpleNamespace(complete=lambda _: json.dumps(review))):
                self.assertEqual(self.request("POST", f"/api/interviews/{latest_id}/review", {})[0], 200)
        status, data = self.request("GET", "/api/growth-memory")
        self.assertEqual((status, data["memory"]["open_action_count"]), (200, 10))
        with patch.object(web_app, "build_model", return_value=SimpleNamespace(complete=lambda _: "{}")):
            status, data = self.request("POST", "/api/growth-report", {})
        self.assertEqual(status, 200, data)
        top, *alternatives = data["report"]["priority_training"]
        self.assertEqual(len(alternatives), 3)
        self.assertEqual(top["action"], "第5场 · 对齐指标分母")
        self.assertEqual(top["source_interview_id"], latest_id)
        self.assertIn("第5场", top["source"])
        self.assertEqual(top["success_criterion"], "分子分母均为去重用户数")

    def test_growth_report_discards_result_if_sources_change_during_generation(self):
        self._add_two_reviewed_interviews()

        def complete(_prompt):
            self.overrides.upsert("metrics_experiment__attribution", "归因练习", True)
            return '{"summary":"过期报告"}'

        with patch.object(web_app, "build_model", return_value=SimpleNamespace(complete=complete)):
            status, body = self.request("POST", "/api/growth-report", {})
        self.assertEqual((status, body["code"]), (409, "report_sources_changed"))
        self.assertNotIn("report", body)

    def test_status_and_retention_contracts_require_their_gates(self):
        status, body = self.request("POST", "/api/research/%s/status" % self.source["id"], {"status": "auto_approved"})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        status, body = self.request("POST", "/api/research/%s/status" % self.source["id"], {"status": "approved"})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])

        status, body = self.request("POST", "/api/data/retention", {"retention_days": 30})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])

        status, body = self.request("POST", "/api/data/retention", {"retention_days": 30, "confirm": True})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertIn("cleared", body["retention"])

    def test_retention_uses_the_requested_days_and_refuses_mismatched_preview(self):
        old = self.interviews.create({"company": "甲", "role": "产品", "date": "2023-01-01", "transcript": "旧转写"})
        with patch.dict(os.environ, {"APP_RETENTION_DAYS": "0"}):
            status, body = self.request("GET", "/api/data/retention?retention_days=30")
        self.assertEqual(status, 200)
        policy = body["policy"]
        self.assertEqual(policy["retention_days"], 30)
        self.assertGreater(policy["eligible_records"]["transcripts"], 0)
        request = {"retention_days": 30, "confirm": True}
        status, _ = self.request("POST", "/api/data/retention", {
            **request, "expected_records": {"transcripts": 0, "research_excerpts": 0},
        })
        self.assertEqual(status, 409)
        self.assertEqual(self.interviews.get(old["id"])["transcript"], "旧转写")
        status, body = self.request("POST", "/api/data/retention", {
            **request, "expected_records": policy["eligible_records"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["retention"]["cleared"], policy["eligible_records"])
        self.assertEqual(self.interviews.get(old["id"])["transcript"], "")

    def test_retry_reuses_intake_id_and_independent_edits_merge(self):
        intake = {"company": "甲", "role": "产品", "transcript": "候选人的问答", "client_creation_id": "ab" * 16}
        status, body = self.request("POST", "/api/interviews", intake)
        self.assertEqual(status, 201)
        record_id = body["interview"]["id"]
        status, body = self.request("POST", "/api/interviews", intake)
        self.assertEqual(status, 200)
        self.assertTrue(body["reused"])
        self.assertEqual(body["interview"]["id"], record_id)
        path = "/api/interviews/" + record_id
        status, _ = self.request("PUT", path, {
            "job_description": "已经保存的新 JD", "expected_fields": {"job_description": ""},
        })
        self.assertEqual(status, 200)
        status, body = self.request("PUT", path, {
            "outcome": "passed", "outcome_source": "self_reported",
            "expected_fields": {"outcome": "", "outcome_source": ""},
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["interview"]["job_description"], "已经保存的新 JD")
        status, body = self.request("PUT", path, {
            "job_description": "旧标签页的修改", "expected_fields": {"job_description": ""},
        })
        self.assertEqual((status, body["code"]), (409, "interview_edit_conflict"))
        self.assertEqual(self.interviews.get(record_id)["job_description"], "已经保存的新 JD")

    def test_memory_governance_revert_requires_confirmation_and_restores_previous_label(self):
        self.overrides.upsert("gap", "旧标签", False)
        self.overrides.upsert("gap", "新标签", True)
        target = self.overrides.events()[0]
        status, body = self.request("POST", "/api/memory/overrides/audit/%s/revert" % target["id"], {})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        status, body = self.request("POST", "/api/memory/overrides/audit/%s/revert" % target["id"], {"confirm": True})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["event"]["action"], "revert")
        self.assertEqual(self.overrides.list()["gap"]["title"], "旧标签")
        self.assertFalse(self.overrides.list()["gap"]["ignored"])

    def test_undo_is_ordered_per_label_and_cannot_be_replayed(self):
        def undo(event):
            return self.request("POST", "/api/memory/overrides/audit/%s/revert" % event["id"], {"confirm": True})[0]

        self.overrides.upsert("gap", "第一版")
        self.overrides.upsert("gap", "第二版", True)
        self.overrides.upsert("practice/gap", "练习")
        latest, first = self.overrides.events_for_scope("personal")
        self.assertFalse(first["can_revert"])
        self.assertTrue(latest["can_revert"])
        self.assertEqual(undo(first), 400)
        self.assertTrue(self.overrides.list()["gap"]["ignored"])
        self.assertEqual(undo(latest), 200)
        self.assertEqual(undo(latest), 400)
        self.assertTrue(self.overrides.events_for_scope("personal")[-1]["can_revert"])
        self.overrides.delete("gap")
        deletion = self.overrides.events()[0]
        self.assertEqual(undo(first), 400)
        self.assertEqual(undo(deletion), 200)
        self.assertEqual(undo(first), 200)
        self.assertEqual(list(self.overrides.list()), ["practice/gap"])

    def test_public_health_and_backup_contracts_do_not_leak_local_paths(self):
        backup = create_backup(self.tmp.name, {
            "interviews": [],
            "resumes": [],
            "research": [],
            "memory_overrides": {},
        })
        status, body = self.request("GET", "/api/backups")
        self.assertEqual(status, 200)
        self.assertNotIn("path", body["backups"][0])
        status, body = self.request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertNotIn(self.tmp.name, json.dumps(body, ensure_ascii=False))
        self.assertIn("tasks", body)
        self.assertIn("operations", body)
        status, body = self.request("POST", "/api/backup", {})
        self.assertEqual(status, 201)
        self.assertNotIn("path", body["backup"])
        self.assertNotEqual(backup["backup_id"], "")

    def test_api_rate_limit_is_bounded_and_health_probe_is_exempt(self):
        with patch.dict(os.environ, {"APP_RATE_LIMIT_PER_MINUTE": "1"}, clear=False):
            web_app._request_buckets.clear()
            status, body = self.request("GET", "/api/recovery")
            self.assertEqual(status, 200)
            self.assertTrue(body["ok"])
            status, body = self.request("GET", "/api/recovery")
            self.assertEqual(status, 429)
            self.assertFalse(body["ok"])
            status, body = self.request("GET", "/healthz")
            self.assertEqual(status, 200)
            self.assertTrue(body["ok"])
        web_app._request_buckets.clear()

    def test_manual_research_route_rejects_non_public_host(self):
        status, body = self.request("POST", "/api/research", {
            "title": "外部候选",
            "url": "https://example.com/post",
            "source_text": "原帖正文 " * 30,
        })
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(self.research.list()[0]["id"], self.source["id"])

    def test_discovery_route_exposes_bounded_fetch_boundary_and_query_path(self):
        candidates = [{
            "url": "https://www.xiaohongshu.com/explore/demo",
            "title": "公开候选",
            "search_query": "site:xiaohongshu.com/explore 示例公司 产品经理 面经",
            "fetch_status": "not_attempted",
        }]
        with patch.object(web_app, "build_model", return_value=object()), patch.object(
            web_app, "discover_public_sources", return_value=candidates
        ):
            status, body = self.request("POST", "/api/research/discover", {
                "company": "示例公司",
                "role": "产品经理",
                "round_name": "一面",
                "topic": "指标",
                "platform": "xiaohongshu",
            })
        self.assertEqual(status, 200)
        meta = body["search_meta"]
        self.assertEqual(meta["mode"], "public_discovery_with_bounded_fetch")
        self.assertTrue(meta["auto_fetch"])
        self.assertEqual(meta["relevance_method"], "deterministic_v1")
        self.assertEqual(meta["query_source"], "deterministic_jd")
        self.assertEqual(meta["fetch_status_counts"], {"not_attempted": 1})
        self.assertIn("site:xiaohongshu.com/explore", meta["queries_tried"][0])

    def test_note_questions_report_research_context_boundary(self):
        with patch.object(web_app, "build_model", return_value=object()), patch.object(
            web_app, "generate_note_questions", return_value={"questions": [{"id": "common_1", "question": "问题"}]}
        ):
            status, body = self.request("POST", "/api/note-questions", {
                "job_description": "负责指标设计和跨团队推进，要求根据数据验证方案。",
                "resume_context": "做过一个增长项目，负责需求拆解和上线复盘。",
                "research_context": [{"title": "公开候选", "research_id": "unbound-demo"}],
            })
        self.assertEqual(status, 200)
        self.assertEqual(body["research_meta"]["provided_count"], 1)
        self.assertEqual(body["research_meta"]["approved_count"], 0)
        self.assertEqual(body["research_meta"]["mode"], "jd_and_research")
        self.assertIn("不进入本场表现证据", body["research_meta"]["note"])

    def test_agent_route_can_reuse_recent_local_candidates_without_model_call(self):
        query = build_search_queries("示例公司", "产品经理", "一面", "指标", "xiaohongshu")[0]
        for index in range(3):
            self.research.create({
                "title": "缓存候选 %s" % index,
                "url": "https://www.xiaohongshu.com/explore/cached-%s" % index,
                "platform_id": "xiaohongshu",
                "search_query": query,
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
            })
        with patch.object(web_app, "build_model", side_effect=AssertionError("cache should avoid model")):
            status, body = self.request("POST", "/api/research/agent", {
                "company": "示例公司",
                "role": "产品经理",
                "round_name": "一面",
                "topic": "指标",
                "platform": "xiaohongshu",
            })
        self.assertEqual(status, 200)
        self.assertTrue(body["search_meta"]["cache_hit"])
        self.assertEqual(body["trace"][0]["action"], "cache")

    def test_agent_request_derives_search_topic_from_jd_analysis(self):
        result = {
            "collected": [],
            "trace": [],
            "stop_reason": "测试",
            "found_enough": False,
            "search_meta": {},
        }
        with patch.object(web_app, "build_model", return_value=object()), patch.object(
            web_app, "run_research_agent", return_value=result
        ) as run_agent, patch.object(
            web_app, "persist_agent_candidates", return_value={"persisted": [], "assessed": [], "skipped": []}
        ):
            web_app.run_research_agent_request({
                "company": "示例公司",
                "role": "产品经理",
                "round_name": "一面",
                "topic": "",
                "job_description": "负责增长指标和实验设计的产品经理岗位。",
                "jd_analysis": {"search_topics": ["增长指标"], "interview_focus": ["归因验证"]},
                "platform": "xiaohongshu",
            })
        self.assertIn("增长指标", run_agent.call_args.args[4])
        self.assertIn("归因验证", run_agent.call_args.args[4])

    def test_persist_agent_candidates_upgrades_empty_shell_record_and_reassesses(self):
        fetched_text = "自动读取到的公开正文，包含具体轮次、指标追问和项目取舍。" * 20
        assessment = {
            "recommendation": "needs_review",
            "confidence": 72,
            "summary": "正文已读取，仍需确认来源真实性。",
            "claims": [],
            "question_leads": [],
            "credibility_signals": [],
            "concerns": ["自动读取未人工确认"],
            "review_reason": "测试",
        }
        with patch.object(web_app, "assess_public_source", return_value=assessment) as assess:
            result = web_app.persist_agent_candidates(object(), [{
                "url": self.source["url"],
                "title": "更新后的公开候选",
                "source_text": fetched_text,
                "provenance_status": "auto_fetched_unverified",
                "fetch_status": "fetched_metadata",
            }])
        stored = self.research.get(self.source["id"])
        self.assertEqual(stored["status"], "needs_review")
        self.assertEqual(stored["source_text"], fetched_text[:18000])
        self.assertEqual(len(result["assessed"]), 1)
        assess.assert_called_once()

    def test_persist_agent_candidates_never_overwrites_existing_manual_excerpt(self):
        manual = self.research.create({
            "title": "人工摘录",
            "url": "https://www.xiaohongshu.com/explore/manual",
            "source_text": "人工摘录正文 " * 30,
        })
        original = self.research.get(manual["id"])["source_text"]
        result = web_app.persist_agent_candidates(object(), [{
            "url": manual["url"],
            "title": "自动读取版本",
            "source_text": "自动正文 " * 40,
            "provenance_status": "auto_fetched_unverified",
        }])
        self.assertEqual(self.research.get(manual["id"])["source_text"], original)
        self.assertEqual(result["assessed"], [])

    def test_async_agent_exposes_status_and_result(self):
        result = {
            "collected": [],
            "persisted": [],
            "assessed": [],
            "skipped": [],
            "trace": [],
            "stop_reason": "测试完成",
            "found_enough": False,
            "search_meta": {"cache_hit": False},
        }
        with patch.object(web_app, "run_research_agent_request", return_value=result):
            status, body = self.request("POST", "/api/research/agent", {
                "company": "示例公司",
                "role": "产品经理",
                "async": True,
            })
        self.assertEqual(status, 202)
        task_id = body["task"]["id"]
        for _ in range(50):
            status, task_body = self.request("GET", "/api/tasks/%s" % task_id)
            self.assertEqual(status, 200)
            if task_body["task"]["status"] == "succeeded":
                break
            time.sleep(0.01)
        self.assertEqual(task_body["task"]["status"], "succeeded")
        self.assertEqual(task_body["task"]["result"]["stop_reason"], "测试完成")
        self.assertNotIn("company", json.dumps(task_body, ensure_ascii=False))

    def test_async_review_exposes_status_and_result(self):
        result = {"interview": {"id": self.interview["id"], "review": {"schema_version": "2.1"}}}
        with patch.object(web_app, "run_review_request", return_value=result):
            status, body = self.request("POST", "/api/interviews/%s/review" % self.interview["id"], {"async": True})
        self.assertEqual(status, 202)
        task_id = body["task"]["id"]
        for _ in range(50):
            status, task_body = self.request("GET", "/api/tasks/%s" % task_id)
            if task_body["task"]["status"] == "succeeded":
                break
            time.sleep(0.01)
        self.assertEqual(task_body["task"]["status"], "succeeded")
        self.assertEqual(task_body["task"]["result"]["interview"]["id"], self.interview["id"])

    def test_async_transcription_owns_temporary_file_until_worker_finishes(self):
        class MultipartHandler(self.ProbeHandler):
            def read_multipart(self, *_args):
                return {
                    "consent": SimpleNamespace(text="true"),
                    "async": SimpleNamespace(text="true"),
                    "audio": SimpleNamespace(filename="clip.mp3", content_type="audio/mpeg", value=b"audio-bytes"),
                }

        handler = MultipartHandler("/api/transcribe")
        with patch.object(web_app, "build_model", return_value=object()), patch.object(
            web_app, "transcribe_audio", return_value={"transcript": "异步转写结果", "language": "zh", "notes": ""}
        ):
            web_app.AssistantHandler.do_POST(handler)
        self.assertEqual(handler.responses[0][0], 202)
        task_id = handler.responses[0][1]["task"]["id"]
        for _ in range(50):
            status, task_body = self.request("GET", "/api/tasks/%s" % task_id)
            if task_body["task"]["status"] == "succeeded":
                break
            time.sleep(0.01)
        self.assertEqual(task_body["task"]["result"]["transcription"]["transcript"], "异步转写结果")

    def test_task_cancel_route_cancels_queued_work(self):
        started = threading.Event()
        release = threading.Event()
        blocker = web_app.TASKS.submit("blocker", lambda: (started.set(), release.wait(1), {})[2])
        self.assertTrue(started.wait(1))
        queued = web_app.TASKS.submit("queued", lambda: {})
        status, body = self.request("POST", "/api/tasks/%s/cancel" % queued["id"], {})
        self.assertEqual(status, 202)
        self.assertEqual(body["task"]["status"], "cancelled")
        release.set()
        for _ in range(50):
            if web_app.TASKS.get(blocker["id"])["status"] == "succeeded":
                break
            time.sleep(0.01)

    def test_candidate_import_auto_fills_public_excerpt_without_approving_source(self):
        candidate = {
            "title": "自动读取候选",
            "url": "https://www.xiaohongshu.com/explore/auto-fill",
            "platform": "小红书",
            "platform_id": "xiaohongshu",
        }
        enriched = dict(candidate)
        enriched.update({
            "source_text": "公开页面可见正文，包含面试题目、项目追问和指标讨论。" * 12,
            "fetch_status": "fetched_metadata",
            "fetch": {"fetch_status": "fetched_metadata", "fetch_reason": "已读取公开页面"},
        })
        with patch.object(web_app, "enrich_public_candidate", return_value=enriched):
            status, body = self.request("POST", "/api/research/candidate", {"candidate": candidate})
        self.assertEqual(status, 201)
        self.assertFalse(body["existing"])
        self.assertEqual(body["research"]["status"], "candidate")
        self.assertGreaterEqual(len(body["research"]["source_text"]), 80)
        self.assertEqual(body["research"]["fetch_status"], "fetched_metadata")
        self.assertIn("自动读取", body["research"]["notes"])

    def test_temporary_cleanup_failure_cannot_mask_response(self):
        path = os.path.join(self.tmp.name, "temporary-upload")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("temporary")
        with patch.object(web_app.os, "remove", side_effect=OSError("busy")):
            web_app._remove_temporary_file(path)
        self.assertTrue(os.path.exists(path))

    def test_stale_upload_cleanup_is_scoped_to_known_prefixes(self):
        temporary_root = os.path.join(self.tmp.name, "temporary_uploads")
        os.makedirs(temporary_root, exist_ok=True)
        stale_audio = os.path.join(temporary_root, "autumn-audio-stale.mp3")
        stale_resume = os.path.join(temporary_root, "autumn-resume-stale.pdf")
        unrelated = os.path.join(temporary_root, "keep-this.txt")
        for path in (stale_audio, stale_resume, unrelated):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("temporary")
        removed = web_app.cleanup_stale_uploads()
        self.assertEqual(removed, {"audio": 1, "resume": 1})
        self.assertFalse(os.path.exists(stale_audio))
        self.assertFalse(os.path.exists(stale_resume))
        self.assertTrue(os.path.exists(unrelated))

    def test_corrupt_store_returns_recoverable_service_error(self):
        with open(self.interviews.path, "w", encoding="utf-8") as handle:
            handle.write("{broken")
        status, body = self.request("GET", "/api/interviews")
        self.assertEqual(status, 503)
        self.assertFalse(body["ok"])
        self.assertIn("恢复备份", body["error"])

    def test_training_attempt_route_enforces_phase_contract(self):
        self.interviews.save_review(self.interview["id"], {"action_plan": [{"id": "a1", "action": "练习"}]})
        status, body = self.request("POST", "/api/interviews/%s/actions/a1/attempts" % self.interview["id"], {"phase": "rewrite", "response": "重写"})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        status, body = self.request("POST", "/api/interviews/%s/actions/a1/attempts" % self.interview["id"], {"phase": "pre_test", "response": "原始回答"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(body["interview"]["review"]["action_plan"][0]["training_progress"]["pre_test"])

    def test_action_pass_requires_post_test(self):
        self.interviews.save_review(self.interview["id"], {"action_plan": [{"id": "a1", "action": "练习"}]})
        status, body = self.request(
            "PATCH",
            "/api/interviews/%s/actions/a1" % self.interview["id"],
            {"done": True, "acceptance_status": "passed"},
        )
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertIn("后测", body["error"])

    def test_metadata_update_remains_available_after_transcript_cleanup(self):
        self.interviews.clear_transcripts()
        status, body = self.request(
            "PUT",
            "/api/interviews/%s" % self.interview["id"],
            {
                "company": "示例公司",
                "role": "产品经理",
                "outcome": "passed",
                "outcome_source": "self_reported",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["interview"]["transcript"], "")
        self.assertEqual(body["interview"]["outcome"], "passed")
        self.assertEqual(body["interview"]["outcome_source"], "self_reported")

    def test_research_context_reconciliation_downgrades_removed_source(self):
        snapshot = [{"research_id": self.source["id"], "status": "approved", "title": "候选"}]
        self.research.delete(self.source["id"])
        reconciled = web_app.reconcile_research_context(snapshot)
        self.assertEqual(reconciled[0]["status"], "dismissed")
        self.assertEqual(reconciled[0]["source_state"], "source_removed")
        self.assertFalse(reconciled[0]["citation_allowed"])

    def test_research_context_reconciliation_rejects_unbound_approved_snapshot(self):
        reconciled = web_app.reconcile_research_context([{"status": "approved", "title": "客户端伪造"}])
        self.assertEqual(reconciled[0]["status"], "candidate")
        self.assertEqual(reconciled[0]["source_state"], "source_unbound")
        self.assertFalse(reconciled[0]["citation_allowed"])

    def test_review_route_returns_normalised_v22_contract(self):
        class ReviewModel:
            active_provider = "contract-test"
            model = "contract-model"

            def complete(self, _prompt):
                return json.dumps({
                    "summary": "只返回一个带证据边界的测试复盘。",
                    "skill_diagnosis": [{
                        "skill_id": "metrics_experiment",
                        "score": 5,
                        "dimensions": [{
                            "id": "attribution",
                            "score": 5,
                            "status": "missing",
                            "evidence": "",
                        }],
                    }],
                }, ensure_ascii=False)

        with patch.object(web_app, "build_model", return_value=ReviewModel()):
            status, body = self.request(
                "POST",
                "/api/interviews/%s/review" % self.interview["id"],
                {"redact_company": False},
            )
        self.assertEqual(status, 200)
        review = body["interview"]["review"]
        self.assertEqual(review["schema_version"], "2.2")
        self.assertEqual(len(review["skill_diagnosis"]), 6)
        self.assertEqual(review["scored_by"]["provider"], "contract-test")
        self.assertEqual(review["scored_by"]["model"], "contract-model")
        metrics = next(item for item in review["skill_diagnosis"] if item["skill_id"] == "metrics_experiment")
        self.assertIsNone(metrics["score"])
        self.assertIsNone(metrics["exact_score"])
        self.assertIn("evidence_coverage", review["review_quality"])
        self.assertIsNone(review["score_summary"]["coach_score"])

    def test_restore_failure_rolls_back_all_local_stores(self):
        baseline_interviews = self.interviews.records()
        baseline_research = self.research.list()
        backup = create_backup(self.tmp.name, {
            "interviews": [{"id": "replacement"}],
            "resumes": [],
            "research": [{"id": "replacement-source"}],
            "memory_overrides": {"gap": {"gap_key": "gap"}},
        })
        with patch.object(self.research, "replace_all", side_effect=[RuntimeError("disk error"), None]):
            status, body = self.request("POST", "/api/backup/restore/%s" % backup["backup_id"], {"confirm": True})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(self.interviews.records(), baseline_interviews)
        self.assertEqual(self.research.list(), baseline_research)

    def test_backup_restore_preserves_memory_override_event_history(self):
        self.overrides.upsert("gap", "原始标签", False)
        events = list(reversed(self.overrides.events()))
        backup = create_backup(self.tmp.name, {
            "interviews": self.interviews.records(),
            "resumes": [],
            "research": self.research.list(),
            "memory_overrides": self.overrides.list(),
            "memory_override_events": events,
        })
        self.overrides.upsert("gap", "后来标签", True)
        status, body = self.request("POST", "/api/backup/restore/%s" % backup["backup_id"], {"confirm": True})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(self.overrides.list()["gap"]["title"], "原始标签")
        self.assertEqual(self.overrides.events()[0]["title"], "原始标签")

    def test_restore_rollback_failure_leaves_startup_recovery_marker(self):
        backup = create_backup(self.tmp.name, {
            "interviews": [{"id": "replacement"}],
            "resumes": [],
            "research": [{"id": "replacement-source"}],
            "memory_overrides": {},
        })
        with patch.object(self.research, "replace_all", side_effect=[RuntimeError("disk error"), RuntimeError("rollback error")]):
            status, body = self.request("POST", "/api/backup/restore/%s" % backup["backup_id"], {"confirm": True})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        marker = os.path.join(self.tmp.name, RECOVERY_MARKER_NAME)
        self.assertTrue(os.path.exists(marker))
        status, body = self.request("GET", "/api/recovery")
        self.assertEqual(status, 200)
        self.assertTrue(body["recovery"]["recovery_required"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

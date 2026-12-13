"""Exercise the same create, review and report routes used by the workbench."""
import json
import unittest
from unittest.mock import patch

import test_api_contract as api


QUESTION = "怎么验证增长是方案带来的？"
PROBE = "如何排除外部因素？"
FIRST = "我会比较上线前后的增长。"
CONTROL = "我会随机分流，比较实验组和对照组。"
NEXT_STEP = "先说明随机分组和对照指标，再给出前后变化。"


def transcript(proactive=False):
    first = CONTROL if proactive else FIRST
    supplement = "我还会检查两组上线前的构成。" if proactive else CONTROL
    return f"面试官：{QUESTION}\n候选人：{first}\n面试官追问：{PROBE}\n候选人：{supplement}"


class ComparisonModel:
    model_name = "comparison-double"
    provider = "test"

    def complete(self, prompt):
        if "Reviewed interview records:\n" not in prompt:
            return json.dumps({
                "summary": "讨论了增长归因。",
                "questions": [{
                    "question": QUESTION, "follow_up_questions": [PROBE], "evidence": CONTROL,
                    "skills": ["metrics_experiment"], "score": 3,
                }],
                "skill_diagnosis": [{
                    "skill_id": "metrics_experiment",
                    "dimensions": [{"id": "attribution", "score": 3, "status": "observed", "evidence": CONTROL}],
                }],
            })
        records = json.loads(prompt.split("Reviewed interview records:\n")[1])
        before, after = [row["question_exchanges"][0] for row in records]
        def cite(source):
            turn = next(t for t in source["turns"] if t["text"] == CONTROL and t["role"] == "candidate")
            return {"source_id": source["interview_id"] + ":L" + str(turn["line"]) if changed and source is after else source["source_id"], "line": turn["line"]}

        first_answer = next(t["text"] for t in after["turns"] if t["stage"] == "first_answer")
        changed = first_answer == CONTROL
        comparison = {
            "title": "对照实验的提出时机", "before": cite(before), "after": cite(after),
            "interpretation": "上次追问后才提对照组，这次首答主动提出。" if changed else "两场都在追问后才提对照组。",
            "next_step": NEXT_STEP,
        }
        # An interviewer line, a duplicate interview and a fabricated source must be filtered separately.
        return json.dumps({"answer_comparisons": [
            {**comparison, "before": {**cite(before), "line": 1}},
            {**comparison, "before": cite(after)},
            {**comparison, "after": {"source_id": "invented", "line": 2}},
            comparison,
        ]})


class GrowthComparisonTests(unittest.TestCase):
    def exercise_comparison(self, proactive):
        contract = api.ApiContractTests()
        contract.setUp()
        self.addCleanup(contract.tearDown)
        model = ComparisonModel()
        with patch.object(api.web_app, "build_model", return_value=model):
            reviews = []
            ids = []
            companies = ["合成甲公司", "合成乙公司"]
            for i, material in enumerate([transcript(), transcript(proactive)]):
                status, response = contract.request("POST", "/api/interviews", {
                    "date": f"2026-04-0{i+1}", "company": companies[i], "role": "PM", "transcript": material,
                })
                self.assertEqual(status, 201)
                iid = response["interview"]["id"]
                ids.append(iid)
                status, response = contract.request("POST", f"/api/interviews/{iid}/review", {})
                self.assertEqual(status, 200, response)
                reviews.append(response["interview"]["review"])
            self.assertEqual(reviews[0]["summary"], reviews[1]["summary"])
            self.assertEqual(reviews[0]["score_summary"], reviews[1]["score_summary"])
            self.assertIsNone(reviews[0]["score_summary"]["coach_score"])
            for review in reviews:
                metrics = next(s for s in review["skill_diagnosis"] if s["skill_id"] == "metrics_experiment")
                self.assertEqual(metrics["score"], 3)
            status, response = contract.request("POST", "/api/growth-report", {})
            self.assertEqual(status, 200, response)
        self.assertEqual(response["report"]["question_evidence_coverage"], {"reviewed": 2, "with_exchanges": 2})
        [comparison] = response["report"]["answer_comparisons"]
        self.assertEqual(comparison["next_step"], NEXT_STEP)
        self.assertTrue(comparison["chronological"])
        self.assertEqual([source["interview_id"] for source in comparison["sources"]], ids)
        self.assertEqual([source["company"] for source in comparison["sources"]], companies)
        self.assertEqual([s["cited_line"] for s in comparison["sources"]], [4, 2 if proactive else 4])
        for source in comparison["sources"]:
            self.assertEqual([t["stage"] for t in source["turns"]], ["question", "first_answer", "follow_up", "supplement"])
        return contract, comparison

    def test_prompted_then_proactive_at_equal_scores(self):
        self.assertIn("首答主动", self.exercise_comparison(True)[1]["interpretation"])

    def test_twice_prompted_at_equal_scores(self):
        self.assertIn("两场都在追问后", self.exercise_comparison(False)[1]["interpretation"])

    def test_practice_keeps_the_report_advice_and_rejects_changed_sources(self):
        contract, comparison = self.exercise_comparison(True)
        before, after = comparison["sources"]
        path = "/api/interviews/{interview_id}/questions/{question_id}/attempts"
        refs = [{k: s[k] for k in ("question_id", "interview_id", "cited_line")} for s in (before, after)]
        context = {"advice": comparison["next_step"], "signature": after["practice_signature"], "sources": refs}
        payload = {"comparison": context, "response": "我的第二次首答。"}
        submit = lambda src, body: contract.request("POST", path.format(**src), body)
        self.assertNotIn("practice_signature", before)
        self.assertEqual(submit(before, payload)[0], 409)
        self.assertEqual(submit(after, {**payload, "comparison": {**context, "advice": "另一项建议"}})[0], 409)
        self.assertEqual(submit(after, {**payload, "comparison": {**context, "sources": refs[::-1]}})[0], 409)

        status, data = submit(after, payload)
        self.assertEqual(status, 200, data)
        question = data["interview"]["review"]["questions"][0]
        self.assertNotEqual(question["next_practice"], NEXT_STEP)
        trial, = question["attempts"]
        self.assertEqual((trial["advice"], trial["question"], trial["response"]), (NEXT_STEP, QUESTION, payload["response"]))
        self.assertNotEqual(trial["advice_id"], question["advice_id"])
        self.assertEqual(trial["practice_source"], "growth_comparison")
        self.assertEqual([s["cited_line"] for s in trial["sources"]], [4, 2])
        self.assertEqual([s["company"] for s in trial["sources"]], [before["company"], after["company"]])
        # A separate local practice neither changes the archived report instruction nor invalidates it.
        ordinary = {"advice_id": question["advice_id"], "response": "单场练习。"}
        self.assertEqual(submit(after, ordinary)[0], 200)
        self.assertEqual(submit(after, payload)[0], 200)
        contract.interviews.delete(before["interview_id"])
        self.assertEqual(submit(after, payload)[0], 409)
        _, data = contract.request("GET", "/api/interviews/" + after["interview_id"])
        saved = data["interview"]["review"]["questions"][0]["attempts"]
        self.assertEqual([a["advice"] for a in saved], [NEXT_STEP, question["next_practice"], NEXT_STEP])
        self.assertEqual(saved[0], trial)

    def test_cross_company_questions_require_compatible_tasks_when_both_are_tagged(self):
        from core.growth_comparison import answer_comparisons, report_exchanges

        def exchange(iid, question, answer, skills):
            return report_exchanges({
                "id": iid, "date": "2026-04-0" + iid, "company": "合成公司" + iid, "role": "产品经理",
                "transcript": f"面试官：{question}\n候选人：{answer}",
                "review": {"questions": [{"question": question, "skills": skills}]},
            })[0]

        prior = exchange("1", QUESTION, FIRST, ["metrics_experiment", "structured_communication"])
        for question, answer, skills, expected in (
            ("怎么跟研发协调排期？", "我先核对人力和上线日。", ["execution_collaboration"], False),
            ("怎么跟研发协调排期？", "我先核对人力和上线日。", ["推进与协作", "结构化表达"], False),
            ("你会怎样安排回答顺序？", "我先给结论再说依据。", ["结构化表达"], False),
            ("怎样排除同期促销的影响？", CONTROL, ["指标与实验"], True),
            (QUESTION, CONTROL, ["execution_collaboration"], True),
            ("怎样排除同期促销的影响？", CONTROL, [], True),
            ("怎样排除同期促销的影响？", CONTROL, ["旧标签"], True),
        ):
            with self.subTest(question=question, skills=skills):
                current = exchange("2", question, answer, skills)
                sources = {s["source_id"]: s for s in (prior, current)}
                proposal = {
                    "before": {"source_id": prior["source_id"], "line": 2},
                    "after": {"source_id": current["source_id"], "line": 2},
                    "title": "归因", "interpretation": "首答提出对照组。", "next_step": NEXT_STEP,
                }
                results = answer_comparisons([proposal], sources)
                self.assertEqual(bool(results), expected)
                if expected:
                    self.assertEqual([r["turns"][0]["text"] for r in results[0]["sources"]], [QUESTION, question])

    def test_same_day_rounds_and_unknown_order(self):
        from core.growth_comparison import answer_comparisons, report_exchanges

        questions = [{"question": QUESTION, "skills": ["metrics_experiment"]}]
        def source(iid, round_name):
            return report_exchanges({
                "id": iid, "application_id": "same-application", "role": "PM", "company": "同一家公司",
                "date": "2026-05-01", "round_name": round_name,
                "transcript": transcript(iid == "b"), "review": {"questions": questions},
            })[0]

        before, after = source("a", "一面"), source("b", "二面")
        refs = {s["source_id"]: s for s in [before, after]}
        proposed = {
            "title": "归因", "interpretation": "在首答提出对照组。", "next_step": NEXT_STEP,
            "before": {"source_id": before["source_id"], "line": 4}, "after": {"source_id": after["source_id"], "line": 2},
        }
        ordered, = answer_comparisons([proposed], refs)
        self.assertTrue(ordered["chronological"])
        # Two same-named jobs at the same employer can involve different teams and rounds.
        after["application_id"] = "different-application"
        cross_company, = answer_comparisons([proposed], refs)
        self.assertFalse(cross_company["chronological"])
        self.assertNotIn(proposed["interpretation"], cross_company["interpretation"])
        after["application_id"] = before["application_id"] = ""
        legacy, = answer_comparisons([proposed], refs)
        self.assertFalse(legacy["chronological"])
        after.update(round_name="", date="")
        neutral, = answer_comparisons([proposed], refs)
        self.assertFalse(neutral["chronological"])
        self.assertIn("顺序待确认", neutral["interpretation"])
        self.assertNotIn(proposed["interpretation"], neutral["interpretation"])

    def test_legacy_same_cause_requires_two_checked_gap_quotes(self):
        from core.growth_memory import build_candidate_memory
        from core.interview_review import _normalise_growth_report

        quotes = ["我只比较了上线前后的变化。", "只看涨幅，没有安排对照实验。"]
        gap_key = "metrics_experiment__attribution"
        records = [{
            "id": str(i), "company": ("合成甲公司", "合成乙公司")[i], "role": ("增长产品经理", "策略产品经理")[i],
            "transcript": "候选人：" + quote,
            "review": {"gaps": [{"title": "归因", "canonical_gap_id": gap_key, "evidence": quote}]},
        } for i, quote in enumerate(quotes)]
        memory = build_candidate_memory(records)
        self.assertEqual(memory["recurring_gaps"][0]["status"], "compare")
        self.assertEqual(_normalise_growth_report({}, memory)["recurring_patterns"], [])
        unsupported = "未经核对的结论"
        raw = {key: unsupported for key in ("summary", "stage_assessment", "data_quality")}
        refs = [{"interview_id": str(i), "evidence": quote} for i, quote in enumerate(quotes)]
        reason = "都缺少区分方案效果与同期变化的对照。"
        raw["recurring_patterns"] = [{"gap_key": gap_key, "common_reason": reason, "sources": refs}]
        result = _normalise_growth_report(raw, memory)
        pattern, = result["recurring_patterns"]
        self.assertEqual(pattern["confirmation_source"], "report_comparison")
        self.assertIn("1 类由本次报告对照原话后确认", result["summary"])
        self.assertEqual((pattern["reason"], pattern["interview_count"], pattern["occurrences"]), (reason, 2, 2))
        self.assertNotIn(unsupported, str(result))
        refs[1]["evidence"] = "这条引用不在第二场。"
        result = _normalise_growth_report(raw, memory)
        self.assertEqual(result["recurring_patterns"], [])
        self.assertNotIn(unsupported, str(result))


class ReviewFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.contract = api.ApiContractTests()
        self.contract.setUp()
        self.addCleanup(self.contract.tearDown)
        self.request = self.contract.request

    def create_reviewed(self, material):
        status, result = self.request("POST", "/api/interviews", {
            "company": "合成", "role": "PM", "transcript": material,
        })
        self.assertEqual(status, 201)
        path = "/api/interviews/" + result["interview"]["id"]
        with patch.object(api.web_app, "build_model", return_value=ComparisonModel()):
            status, result = self.request("POST", path + "/review", {})
        self.assertEqual(status, 200)
        return path, result["interview"]

    def edit(self, path, material):
        status, result = self.request("PUT", path, {"company": "合成", "role": "PM", "transcript": material})
        self.assertEqual(status, 200)
        return result["interview"]

    def test_empty_review_can_be_reopened_repaired_and_compared(self):
        # Two measured reviews with zero scored skills: one contains a grounded handwritten note.
        note = "我先排查新客首周的回访率，再按来源查看差异。"
        with patch.object(api.web_app, "build_model") as build:
            def reviewed(material, evidence):
                body = {"company": "合成", "role": "PM", "transcript": material}
                status, data = self.request("POST", "/api/interviews", body)
                self.assertEqual(status, 201)
                path = "/api/interviews/" + data["interview"]["id"]
                build.return_value.complete.return_value = json.dumps({
                    "summary": "已复盘", "gaps": [{"title": "验证", "evidence": evidence}],
                })
                status, data = self.request("POST", path + "/review", {})
                self.assertEqual(status, 200, data)
                return path, data["interview"]

            empty_path, empty = reviewed("乙公司的业务面。这段材料仅用于验证面试轮次的归属。", "引用不在材料中")
            _, handwritten = reviewed("面后速记，关于留存我当时回答：" + note, note)
            self.assertTrue(empty["needs_review_evidence"])
            self.assertFalse(handwritten["needs_review_evidence"])
            self.assertTrue(self.request("GET", empty_path)[1]["interview"]["needs_review_evidence"])
            rows = {row["id"]: row for row in self.request("GET", "/api/interviews")[1]["interviews"]}
            self.assertTrue(rows[empty["id"]]["has_review"])
            self.assertTrue(rows[empty["id"]]["needs_review_evidence"])
            memory = self.request("GET", "/api/growth-memory")[1]["memory"]
            self.assertEqual((memory["reviewed_interviews"], memory["insufficient_evidence_review_count"]), (1, 1))
            self.assertEqual([row["id"] for row in memory["timeline"]], [handwritten["id"]])
            build.reset_mock()
            status, error = self.request("POST", "/api/growth-report", {})
            self.assertEqual((status, error["code"]), (400, "insufficient_reviews"))
            self.assertIn("原文依据", error["error"])
            build.assert_not_called()

            self.edit(empty_path, transcript())
            build.return_value.complete.return_value = json.dumps({"questions": [{"question": QUESTION, "evidence": FIRST}]})
            status, fixed = self.request("POST", empty_path + "/review", {})
            self.assertEqual(status, 200, fixed)
            self.assertFalse(fixed["interview"]["needs_review_evidence"])
            build.return_value.complete.return_value = "{}"
            status, result = self.request("POST", "/api/growth-report", {})
            self.assertEqual(status, 200, result)
            self.assertEqual(result["report"]["question_evidence_coverage"], {"reviewed": 2, "with_exchanges": 1})

    def test_older_reviews_without_measurements_keep_their_status(self):
        from core.review_identity import has_current_review, review_needs_evidence
        record = {"review": {"summary": "面后手写复盘。"}, "transcript": "我当时先分析了用户反馈。"}
        self.assertFalse(review_needs_evidence(record))
        self.assertTrue(has_current_review(record))

    def test_replacing_transcript_keeps_attempts_and_excludes_stale_diagnosis(self):
        self.create_reviewed(transcript())
        path, record = self.create_reviewed(transcript(True))
        q = record["review"]["questions"][0]
        self.request("POST", path + "/questions/" + q["question_id"] + "/attempts", {
            "advice_id": q["advice_id"], "response": "保留我的练习",
        })
        revised = transcript(True).replace(CONTROL, "我访谈了五名用户。")
        updated = self.edit(path, revised)
        self.assertTrue(updated["review_stale"])
        self.assertEqual(updated["review"]["questions"][0]["evidence_quality"], "unverified")
        memory = self.request("GET", "/api/growth-memory")[1]["memory"]
        self.assertEqual((memory["reviewed_interviews"], memory["stale_review_count"]), (1, 1))
        with patch.object(api.web_app, "build_model") as build:
            status, result = self.request("POST", "/api/growth-report", {})
            self.assertEqual((status, result["code"]), (400, "insufficient_reviews"))
            build.assert_not_called()
        self.create_reviewed(transcript())
        with patch.object(api.web_app, "build_model") as build:
            build.return_value.complete.return_value = "{}"
            self.assertEqual(self.request("POST", "/api/growth-report", {})[0], 200)
            prompt = build.return_value.complete.call_args.args[0]
            self.assertNotIn(record["id"], prompt)
        with patch.object(api.web_app, "build_model", return_value=ComparisonModel()):
            status, result = self.request("POST", path + "/review", {})
        self.assertEqual(status, 200)
        self.assertFalse(result["interview"].get("review_stale"))
        self.assertEqual(result["interview"]["review"]["questions"][0]["attempts"][0]["response"], "保留我的练习")
        self.assertEqual(self.request("GET", "/api/growth-memory")[1]["memory"]["reviewed_interviews"], 3)

    def test_in_flight_review_cannot_overwrite_an_edited_transcript(self):
        import threading
        import time
        path, old = self.create_reviewed(transcript())
        started, release = threading.Event(), threading.Event()

        class DelayedModel:
            def complete(self, _):
                started.set()
                if not release.wait(5):
                    raise TimeoutError()
                return '{"summary":"过期的后台结果"}'

        with patch.object(api.web_app, "build_model", return_value=DelayedModel()):
            status, result = self.request("POST", path + "/review", {"async": True})
            self.assertEqual(status, 202)
            self.assertTrue(started.wait(5))
            try:
                self.edit(path, transcript(True))
            finally:
                release.set()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                task = self.request("GET", "/api/tasks/" + result["task"]["id"])[1]["task"]
                if task["status"] == "failed":
                    break
                time.sleep(0.01)
            self.assertEqual(task["status"], "failed")
            self.assertIn("转写已变更", task["error"])
        record = self.request("GET", path)[1]["interview"]
        self.assertTrue(record["review_stale"])
        self.assertEqual(record["review"]["summary"], old["review"]["summary"])

    def test_clear_transcripts_preserves_structured_review(self):
        path, _ = self.create_reviewed(transcript())
        self.assertFalse(self.edit(path, transcript()).get("review_stale"))
        status, _ = self.request("POST", "/api/data/cleanup", {"target": "transcripts", "confirm": True})
        self.assertEqual(status, 200)
        record = self.request("GET", path)[1]["interview"]
        self.assertTrue(record["transcript_cleared"])
        self.assertFalse(record.get("review_stale"))
        self.assertEqual(self.request("GET", "/api/growth-memory")[1]["memory"]["reviewed_interviews"], 1)

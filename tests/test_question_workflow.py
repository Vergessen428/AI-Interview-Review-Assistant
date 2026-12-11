"""Round-trip the workbench review and practice endpoints with synthetic records."""
import json
from contextlib import ExitStack
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import web_app
from core.interview_review import repair_question_assessments
from core.interview_store import InterviewStore
from core.memory_override_store import MemoryOverrideStore
from core.research_store import ResearchStore
from core.question_evidence import candidate_quote, complete_block_questions, question_exchanges, transcript_turns
import test_api_contract


class QuestionWorkflowTests(unittest.TestCase):
    ProbeHandler = test_api_contract.ApiContractTests.ProbeHandler
    request = test_api_contract.ApiContractTests.request

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.store = InterviewStore(str(folder / "interviews.json"))
        for name, value in (
            ("STORE", self.store), ("DATA_ROOT", str(folder)),
            ("RESEARCH_STORE", ResearchStore(str(folder / "research.json"))),
            ("MEMORY_OVERRIDES", MemoryOverrideStore(str(folder / "memory.json"))),
        ):
            self.stack.enter_context(patch.object(web_app, name, value))

    def test_nine_questions_and_independent_answers(self):
        questions = [
            {"question": f"项目{i}如何验证？", "evidence": f"这是第{i}题的回答。", "next_practice": "重答验证方法"}
            for i in range(1, 10)
        ]
        actions = [
            {"action": f"练习第{i}题", "source_skill_ids": ["metrics_experiment"]}
            for i in (1, 2)
        ]
        transcript = "\n".join(f"面试官：{q['question']}\n候选人：{q['evidence']}" for q in questions)
        status, result = self.request("POST", "/api/interviews", {"company": "合成", "role": "PM", "transcript": transcript})
        self.assertEqual(status, 201)
        record_url = "/api/interviews/" + result["interview"]["id"]
        questions[1]["evidence"] = questions[0]["evidence"]
        questions[2]["evidence"] = questions[2]["question"]
        model = SimpleNamespace(complete=lambda _: json.dumps({"questions": questions, "action_plan": actions}, ensure_ascii=False))
        self.stack.enter_context(patch.object(web_app, "build_model", return_value=model))
        status, result = self.request("POST", record_url + "/review", {})
        self.assertEqual(status, 200, result)
        review = result["interview"]["review"]
        saved = review["questions"]
        self.assertEqual(len({q["question_id"] for q in saved}), 9)
        self.assertEqual(len({q["advice_id"] for q in saved}), 9)
        self.assertEqual([q["evidence_quality"] for q in saved[:3]], ["verified", "unverified", "unverified"])
        second = saved[1]
        path = record_url + "/questions/" + second["question_id"] + "/attempts"
        self.assertEqual(self.request("POST", path, {"advice_id": saved[0]["advice_id"], "response": "串题"})[0], 404)
        self.assertEqual(self.request("POST", path, {"advice_id": second["advice_id"], "response": "第二题练习"})[0], 200)
        action2 = review["action_plan"][1]["id"]
        self.assertNotEqual(action2, review["action_plan"][0]["id"])
        self.assertEqual(self.request("POST", record_url + "/actions/" + action2 + "/attempts", {"phase": "pre_test", "response": "行动二"})[0], 200)
        self.assertEqual(self.request("POST", record_url + "/review", {})[0], 200)
        status, result = self.request("GET", record_url)
        self.assertEqual(status, 200)
        review = result["interview"]["review"]
        self.assertEqual([len(q.get("attempts", [])) for q in review["questions"]], [0,1,0,0,0,0,0,0,0])
        self.assertEqual([len(a["attempts"]) for a in review["action_plan"]], [0,1])
        ninth = review["questions"][8]
        self.assertEqual(ninth["evidence_source"], {"line": 18, "role": "candidate", "stage": "first_answer", "quote": "这是第9题的回答。"})

        # Output order may vary on rerun. Both references still address their original items.
        questions.reverse()
        actions.reverse()
        _, result = self.request("POST", record_url + "/review", {})
        reordered = result["interview"]["review"]
        attempted = [q for q in reordered["questions"] if q.get("attempts")]
        self.assertEqual([q["question_id"] for q in attempted], [second["question_id"]])
        self.assertEqual([a["id"] for a in reordered["action_plan"] if a.get("attempts")], [action2])

    def test_changed_training_target_archives_attempts_and_rejects_old_forms(self):
        questions = ["参加活动的用户转化更高，怎么归因？", "同一用户有多部设备时怎么分组？"]
        answers = ["主动参加的人可能更愿意购买。", "我会核对同一用户的不同设备。"]
        source = "\n".join(f"面试官：{q}\n候选人：{a}" for q, a in zip(questions, answers))
        url = "/api/interviews/" + self.store.create({"company": "合成", "role": "PM", "transcript": source})["id"]
        raw_questions = [{"question": q, "evidence": a, "next_practice": "给出归因方案",
                          "assessment": "提出了一个可以检验的解释。", "practice_criterion": "给出分组方案"}
                         for q, a in zip(questions, answers)]
        def generate(index, criterion):
            action = {"action": "重答归因题", "source_question": questions[index], "evidence": answers[index],
                      "source_gap_ids": ["metrics_experiment__attribution"], "success_criteria": [criterion],
                      "acceptance_status": "passed"}
            raw = {"questions": raw_questions, "action_plan": [action]}
            with patch.object(web_app, "build_model", return_value=SimpleNamespace(
                    complete=lambda _: json.dumps(raw, ensure_ascii=False))):
                status, result = self.request("POST", url + "/review", {})
            self.assertEqual(status, 200, result)
            return result["interview"]["review"]

        first = generate(0, "指出自选偏差")
        original = first["action_plan"][0]
        self.assertEqual(original["acceptance_status"], "pending")
        old = url + "/actions/" + original["id"]
        for phase in ("pre_test", "rewrite", "post_test"):
            self.assertEqual(self.request("POST", old + "/attempts", {"phase": phase, "response": "自选偏差"})[0], 200)
        self.assertEqual(self.request("PATCH", old, {"done": True, "acceptance_status": "passed",
                                                       "acceptance_note": "通过自选偏差练习"})[0], 200)
        q = first["questions"][1]
        path = url + "/questions/" + q["question_id"] + "/attempts"
        self.assertEqual(self.request("POST", path, {"advice_id": q["advice_id"], "response": "首次试答"})[0], 200)
        raw_questions[1]["practice_criterion"] = "指出同一用户跨设备进入两组的风险"

        # Even identical title and criteria cannot move completed training to another question.
        second = generate(1, "指出自选偏差")
        new = second["action_plan"][0]
        self.assertNotEqual(new["id"], original["id"])
        self.assertEqual((new["acceptance_status"], new["attempts"], new["done"]), ("pending", [], False))
        archived, = second["unmatched_practice"]
        self.assertEqual((archived["id"], archived["acceptance_note"], len(archived["attempts"])),
                         (original["id"], "通过自选偏差练习", 3))
        self.assertEqual(self.request("POST", old + "/attempts", {"phase":"pre_test", "response":"过期表单"})[0], 404)
        new_q = second["questions"][1]
        self.assertEqual(new_q["question_id"], q["question_id"])
        self.assertNotEqual(new_q["advice_id"], q["advice_id"])
        self.assertEqual(new_q["attempts"][0]["advice_id"], q["advice_id"])
        self.assertEqual(new_q["attempts"][0]["practice_criterion"], "给出分组方案")
        self.assertEqual(self.request("POST", path, {"advice_id": q["advice_id"], "response": "过期表单"})[0], 404)
        self.assertEqual(self.request("POST", path, {"advice_id": new_q["advice_id"], "response": "新版试答"})[0], 200)
        path = url + "/actions/" + new["id"] + "/attempts"
        self.assertEqual(self.request("POST", path, {"phase": "pre_test", "response": "另一道题的前测"})[0], 200)
        # Same question and title, different acceptance criteria.
        third = generate(1, "核对用户级分组")
        self.assertNotEqual(third["action_plan"][0]["id"], new["id"])
        self.assertEqual([a["id"] for a in third["unmatched_practice"]], [original["id"], new["id"]])
        self.assertEqual(self.request("GET", url)[1]["interview"]["review"]["unmatched_practice"],
                         third["unmatched_practice"])

    def test_commercial_case_missing_last_opening_keeps_its_own_trial(self):
        # Reopen the archived three-question round even as the importable catalog evolves.
        fixture = Path(__file__).resolve().parent / "fixtures" / "commercial_three_questions.txt"
        transcript = fixture.read_text(encoding="utf-8")
        turns = transcript_turns(transcript)
        openings = [t for t in turns if t["speaker"] == "面试官"]
        probes = [t["text"] for t in turns if t["speaker"] == "面试官追问"]
        self.assertEqual(len(openings), 3)
        last = "如果销售已经答应五家客户下周开放月付，怎么保住实验？"
        self.assertEqual(openings[-1]["text"], last)
        raw = {"questions": [
            {"question": openings[0]["text"], "follow_up_questions": [probes[0]], "score": 3, "assessment": "区分了未付费商家的不同情形。", "evidence": "我想先把没有付费的商家分开。"},
            {"question": openings[1]["text"], "follow_up_questions": [probes[1], last], "score": 4, "assessment": "明确用商户分组以比较两种方案。", "evidence": "我会以商户为单位分组"},
        ]}
        row = self.store.create({"company": "甲", "role": "PM", "transcript": transcript})
        url = "/api/interviews/" + row["id"]
        self.store.save_review(row["id"], raw)
        self.stack.enter_context(patch.object(web_app, "build_model", return_value=SimpleNamespace(
            complete=lambda _: json.dumps(raw, ensure_ascii=False))))
        # Open an archived report, save a trial, and then regenerate with the same imperfect model.
        for method, path in (("GET", url), ("POST", url + "/review")):
            status, result = self.request(method, path, {} if method == "POST" else None)
            self.assertEqual(status, 200, result)
            questions = result["interview"]["review"]["questions"]
            self.assertEqual([q["question"] for q in questions], [t["text"] for t in openings])
            self.assertEqual(questions[1]["follow_up_questions"], [probes[1]])
            self.assertEqual([q["score"] for q in questions], [3, 4, None])
            q = questions[2]
            self.assertEqual(q["question_origin"], "transcript")
            self.assertFalse(q.get("assessment"))
            self.assertFalse(q.get("skills"))
            self.assertFalse(q.get("next_practice"))
            self.assertEqual(q["evidence_source"]["line"], openings[-1]["line"] + 1)
            self.assertEqual(q["evidence_source"]["stage"], "first_answer")
            self.assertTrue(q["evidence_source"]["quote"].startswith("先履行这五家的承诺"))
            if method == "GET":
                qid = q["question_id"]
                trial = self.request("POST", url + "/questions/" + qid + "/attempts",
                                     {"advice_id": q["advice_id"], "response": "先隔离已承诺客户。"})
                self.assertEqual(trial[0], 200, trial[1])
            else:
                self.assertEqual(q["question_id"], qid)
                self.assertEqual([len(item.get("attempts", [])) for item in questions], [0, 0, 1])

    def test_exact_catalog_outlines_all_openings_and_keeps_unverified_assessment_separate(self):
        case = Path(__file__).resolve().parents[1] / "app/web/cases/a-growth-r2.txt"
        transcript = case.read_text(encoding="utf-8").strip()
        turns = transcript_turns(transcript)
        openings = [t for t in turns if t["speaker"] == "面试官"]
        raw = {"questions": [{"question": q["text"], "evidence": "我会先区分增长的随机性。",
                              "assessment": "理解了随机分组。", "score": 5} for q in openings if q["line"] != 5]}
        model = SimpleNamespace(complete=lambda prompt: json.dumps(raw, ensure_ascii=False))
        with patch.object(model, "complete", wraps=model.complete) as completion:
            review = web_app.generate_interview_review(model, {"transcript": transcript})
            self.assertIn("2. L5 报名转化率具体怎么算？ (candidate first answer L6)", completion.call_args_list[0][0][0])
            self.assertEqual(completion.call_count, 2)
        self.assertEqual([q["question"] for q in review["questions"]], [t["text"] for t in openings])
        first, restored = review["questions"][:2]
        self.assertEqual(first["first_answer_source"]["line"], 2)
        self.assertEqual(first["evidence_quality"], "unverified")
        self.assertIsNone(first["evidence_source"])
        self.assertIsNone(first["score"])
        self.assertEqual(restored["question_origin"], "transcript")
        self.assertEqual(restored["first_answer_source"]["line"], 6)
        self.assertFalse(restored["assessment"])
        ordinary = web_app.generate_interview_review(model, {"transcript": transcript + "\n个人补记"})
        self.assertEqual(len(ordinary["questions"]), 4)
        # A model can include the numbered prompt's line marker, but its reference must actually match.
        ex = question_exchanges(transcript, [first])[0]
        quote = first["first_answer_source"]["quote"]
        self.assertEqual(candidate_quote("[L2] 候选人：" + quote, ex)["line"], 2)
        self.assertIsNone(candidate_quote("[L6] 候选人：" + quote, ex))

    def test_partial_review_route_preserves_existing_work_and_rejects_a_changed_source(self):
        row = self.store.create({"company": "合成", "role": "PM",
                                 "transcript": "面试官：怎么分组？\n候选人：我会按账号随机分组。"})
        self.store.save_review(row["id"], {"summary": "原有总结", "questions": [
            {"question": "怎么分组？", "assessment": "引文待复核", "evidence_quality": "unverified"}]})
        before = self.store.get(row["id"])
        qid = before["review"]["questions"][0]["question_id"]
        reply = {"source_line": 2, "evidence": "按账号随机分组", "assessment": "说明了分流单位。", "score": 3}
        corrected = {**before["review"], "questions": [{**before["review"]["questions"][0],
            **reply, "evidence_quality": "verified", "assessment_scored_by": {"stage": "question_citation_review"},
            "evidence_source": {"line": 2, "role": "candidate", "stage": "first_answer", "quote": reply["evidence"]}}]}
        path = "/api/interviews/" + row["id"] + "/review"
        with patch.object(web_app, "build_model"), patch.object(web_app, "repair_question_assessments", return_value=corrected):
            status, result = self.request("POST", path, {"scope": "question_evidence"})
        self.assertEqual((status, result["corrected_questions"]), (200, 1))
        saved = result["interview"]["review"]
        self.assertEqual(saved["summary"], "原有总结")
        self.assertEqual((saved["questions"][0]["score"], saved["questions"][0]["question_id"]), (3, qid))
        self.store.update(row["id"], {"transcript": "新的面试问答原文"})
        with self.assertRaisesRegex(ValueError, "档案已更新"):
            self.store.save_question_assessments(before, corrected)

    def test_verified_numeric_assessment_can_be_repaired_without_losing_the_old_trial(self):
        transcript = "面试官：决定是否扩量？\n候选人：我会暂停扩量。\n面试官追问：怎么验证？\n候选人：我会再用下一批流量验证。"
        quote = "我会暂停扩量。"
        record = self.store.create({"company": "合成", "role": "PM", "transcript": transcript})
        self.store.save_review(record["id"], {"summary": "原总结", "questions": [{
            "question": "决定是否扩量？", "follow_up_questions": ["怎么验证？"], "assessment": "4",
            "score": 4, "evidence_quality": "verified", "evidence": quote, "next_practice": "建立实验护栏指标体系",
        }]})
        path = "/api/interviews/" + record["id"]
        before = self.request("GET", path)[1]["interview"]["review"]["questions"][0]
        qid = before["question_id"]
        self.assertEqual((before["evidence_source"]["line"], before["assessment_status"]), (2, "needs_explanation"))
        self.assertIsNone(before["score"])
        self.assertFalse(before["assessment"])
        self.assertEqual(self.request("POST", f"{path}/questions/{qid}/attempts",
                                      {"advice_id": before["advice_id"], "response": "原练习的试答"})[0], 200)
        model = Mock(model="test-question-feedback", provider_name="test")
        reply = {"source_line": 4, "evidence": "再用下一批流量验证", "assessment": "补答提出用新流量验证，还可说明何时停止试点。",
                 "next_practice": "新试点的区间仍跨过边界时，你会怎么决定？", "score": 3}
        with patch.object(web_app, "build_model", return_value=model):
            def correct(row):
                model.complete.return_value = json.dumps({"assessments": {qid: row}}, ensure_ascii=False)
                status, result = self.request("POST", path + "/review", {"scope": "question_evidence"})
                self.assertEqual(status, 200, result)
                return result
            for invalid in ({"assessment": "评分：4/5（良好）"}, {"next_practice": ""},
                            {"source_line": 3, "evidence": "怎么验证"}):
                with self.subTest(invalid=invalid):
                    failed = correct({**reply, **invalid})
                    self.assertEqual(failed["corrected_questions"], 0)
                    self.assertIsNone(failed["interview"]["review"]["questions"][0]["score"])
            repaired = correct(reply)
            model.complete.reset_mock()
            self.assertEqual(correct(reply)["corrected_questions"], 0)
            model.complete.assert_not_called()
        q, = repaired["interview"]["review"]["questions"]
        self.assertEqual(repaired["corrected_questions"], 1)
        self.assertEqual((q["assessment"], q["score"], q["next_practice"]), (reply["assessment"], 3, reply["next_practice"]))
        self.assertEqual((q["first_answer_source"]["line"], q["evidence_source"]["line"]), (2, 4))
        self.assertEqual(q["assessment_scored_by"]["model"], "test-question-feedback")
        self.assertNotIn("assessment_status", q)
        self.assertEqual(q["unexplained_assessment"], {"assessment": "4", "score": 4})
        self.assertNotEqual(q["advice_id"], before["advice_id"])
        self.assertEqual([t["advice_id"] for t in q["attempts"]], [before["advice_id"]])
        self.assertEqual(self.request("GET", path)[1]["interview"]["review"]["questions"], [q])

    def test_citation_review_sends_only_unresolved_turns_and_updates_independently(self):
        transcript = "面试官：怎么分组？\n候选人：我会按账号随机分组。\n面试官：怎么算分母？\n候选人：参与过的用户去重。"
        questions = [
            {"question_id": "q1", "question": "怎么分组？", "assessment": "需要核对", "score": None,
             "evidence_quality": "unverified", "attempts": [{"response": "已有的试答"}]},
            {"question_id": "q2", "question": "怎么算分母？", "assessment": "能解释用户去重", "score": 4,
             "evidence_quality": "verified", "evidence_source": {"line": 4, "quote": "参与过的用户去重。"}},
        ]
        review = {"questions": questions, "review_quality": {"evidence_coverage": 0.6},
                  "skill_diagnosis": [{"score": 4}], "action_plan": [{"done": True}]}
        reply = {"question_id": "q1", "source_line": 2, "evidence": "按账号随机分组",
                 "assessment": "说明了随机分流的单位。", "score": 3}
        model = SimpleNamespace(provider_name="test", model="question-check",
                                complete=Mock(return_value=json.dumps({"assessments": {"q1": reply}})))
        result = repair_question_assessments(model, transcript, review)
        payload = json.loads(model.complete.call_args[0][0].split("Supplied question exchanges:\n")[1])
        self.assertEqual([item["question_id"] for item in payload], ["q1"])
        self.assertNotIn("参与过的用户", model.complete.call_args[0][0])
        fixed = result["questions"][0]
        self.assertEqual((fixed["assessment"], fixed["score"]), (reply["assessment"], 3))
        self.assertEqual((fixed["evidence_source"]["line"], fixed["evidence_quality"]), (2, "verified"))
        self.assertEqual(fixed["assessment_scored_by"]["model"], "question-check")
        self.assertEqual(fixed["attempts"], questions[0]["attempts"])
        self.assertIs(result["questions"][1], questions[1])
        self.assertIs(result["skill_diagnosis"], review["skill_diagnosis"])
        self.assertIs(result["action_plan"], review["action_plan"])
        self.assertIsNone(review["questions"][0]["score"])
        self.assertIs(repair_question_assessments(model, transcript, result), result)
        model.complete.assert_called_once()
        for row in ({**reply, "source_line": 4, "evidence": "参与过的用户去重"},
                    {**reply, "source_line": 1, "evidence": "怎么分组"},
                    {**reply, "evidence": "我通常随机分组"},
                    {**reply, "question_id": "q2"}, {**reply, "score": 0}):
            with self.subTest(row=row):
                model.complete.reset_mock()
                model.complete.return_value = json.dumps({"assessments": {row["question_id"]: row}})
                self.assertIs(repair_question_assessments(model, transcript, review), review)
                model.complete.assert_called_once()
        model.complete.return_value = '{"assessments":{"q1":' + json.dumps(reply) + ',"q1":' + json.dumps(reply) + '}}'
        self.assertIs(repair_question_assessments(model, transcript, review), review)
        with self.assertRaisesRegex(RuntimeError, "格式无法解析"):
            repair_question_assessments(model, transcript, review, strict_model_errors=True)
        model.complete.side_effect = RuntimeError("model unavailable")
        with self.assertRaisesRegex(RuntimeError, "模型调用失败"):
            repair_question_assessments(model, transcript, review, strict_model_errors=True)
        self.assertIs(repair_question_assessments(model, transcript, review), review)

    def test_pasted_six_line_excerpt_restores_and_assesses_the_second_opening(self):
        case = Path(__file__).resolve().parents[1] / "app/web/cases/a-growth-r2.txt"
        transcript = "\n".join(case.read_text().splitlines()[:6])
        original, second = [t for t in transcript_turns(transcript) if t["speaker"] == "面试官"]
        source = "我用提交报名的用户数除以总浏览量。"
        review = {"questions": [{"question": original["text"], "follow_up_questions": [second["text"]],
                                 "assessment": "说明了分组比较的办法。", "score": 3, "evidence": "比较实验组和对照组的报名率"}]}
        model = Mock(provider_name="test", model="test-excerpt")
        def generated(prompt):
            if "Supplied question exchanges:" not in prompt:
                self.assertIn("2. L5 " + second["text"], prompt)
                return json.dumps(review, ensure_ascii=False)
            exchanges = json.loads(prompt.split("Supplied question exchanges:\n", 1)[-1])
            self.assertEqual(len(exchanges), 1)
            item, = exchanges
            self.assertEqual([(t["line"], t["stage"]) for t in item["turns"]], [(5, "question"), (6, "first_answer")])
            return json.dumps({"assessments": {item["question_id"]: {
                "source_line": 6, "evidence": source, "assessment": "分子用了人数，分母用了浏览量，需统一到去重用户。",
                "score": 2, "next_practice": "同一个人浏览三次又报名，分母和分子各加几？",
            }}}, ensure_ascii=False)
        model.complete.side_effect = generated
        record = self.request("POST", "/api/interviews", {"company": "独立测试", "role": "PM", "transcript": transcript})[1]["interview"]
        path = "/api/interviews/" + record["id"]
        with patch.object(web_app, "build_model", return_value=model):
            code, response = self.request("POST", path + "/review", {})
        self.assertEqual(code, 200, response)
        self.assertEqual(model.complete.call_count, 2)
        one, two = self.request("GET", path)[1]["interview"]["review"]["questions"]
        self.assertEqual([q["question"] for q in (one, two)], [original["text"], second["text"]])
        self.assertNotIn(second["text"], one["follow_up_questions"])
        self.assertEqual([q["evidence_source"]["line"] for q in (one, two)], [2, 6])
        self.assertEqual((two["question_origin"], two["score"], two["assessment_scored_by"]["model"]), ("transcript", 2, "test-excerpt"))
        self.assertNotIn("assessment_status", two)

    def test_ambiguous_speaker_changes_are_not_promoted(self):
        first = "怎么验证月付收入？"
        probe = "能再具体说说吗？"
        raw = [{"question": first, "follow_up_questions": [probe]}]
        for transcript in (
            f"面试官：{first}\n候选人：按商户分组。\n\n面试官：{probe}\n候选人：观察八周毛利。",
            f"面试官：{first}\n候选人：按商户分组。\n面试官追问：为什么？\n候选人：避免串组。\n\n面试官：{probe}\n候选人：观察八周毛利。",
            f"面试官：{first}\n候选人：按商户分组。\n面试官：{probe}\n候选人：观察八周毛利。\n面试官追问：为什么？\n候选人：避免串组。",
        ):
            with self.subTest(transcript=transcript):
                self.assertEqual(complete_block_questions(transcript, raw), raw)

    def test_workspace_preview_only_uses_current_sourced_questions(self):
        question = "报名率的分母怎么算？"
        reply = "用同一周期内去重的访问用户数。"
        transcript = f"面试官：{question}\n候选人：{reply}"
        row = self.store.create({"company": "合成", "role": "PM", "transcript": transcript})
        questions = [{"question": "另一份面试的题目", "evidence": reply},
                     {"question": question, "evidence": reply}]
        model = SimpleNamespace(complete=lambda _: json.dumps({"questions": questions}, ensure_ascii=False))
        self.stack.enter_context(patch.object(web_app, "build_model", return_value=model))
        url = "/api/interviews/" + row["id"] + "/review"

        def preview():
            return self.request("GET", "/api/interviews")[1]["interviews"][0]["preview_question"]

        self.assertEqual(self.request("POST", url, {})[0], 200)
        self.assertEqual(preview(), question)
        self.store.update(row["id"], {"transcript": transcript + "补充材料。"})
        self.assertEqual(preview(), "")
        self.assertEqual(self.request("POST", url, {})[0], 200)
        self.assertEqual(preview(), question)
        self.store.clear_transcripts()
        self.assertEqual(preview(), "")

    def test_imported_transcript_roles_and_line_numbers(self):
        srt = "\ufeff1\n00:00:00,000 --> 00:00:02,000\n面试官：举个例子？\n\n2\n00:00:02,000 --> 00:00:04,000\n候选人：我设置了对照组。"
        markdown = "- **面试官：** 举个例子？\n1. **候选人**：我设置了对照组。"
        timestamped = "[00:00] 面试官：举个例子？\n[00:02] 说话人2（候选人）：我设置了对照组。"
        notes = "Q: 举个例子？\nA: 我设置了对照组。"
        for transcript, answer_line in [(srt, 7), (markdown, 2), (timestamped, 2), (notes, 2)]:
            with self.subTest(transcript=transcript):
                exchange, = question_exchanges(transcript, [{"question": "举个例子？"}])
                self.assertEqual(candidate_quote("我设置了对照组。", exchange)["line"], answer_line)
        unknown = "[00:00] 面试官：举个例子？\n[00:02] 说话人2：我设置了对照组。"
        self.assertEqual(transcript_turns(unknown)[1]["role"], "unknown")
        self.assertEqual(len(question_exchanges(unknown, [{"question": "举个例子？"}])[0]), 1)

    def test_ambiguous_legacy_trials_stay_with_original_record(self):
        record = self.store.create({"company": "合成", "role": "PM", "transcript": "手写速记"})
        legacy = [
            {"id": "shared", "action": title, "source_skill_ids": ["metrics_experiment"],
             "attempts": [{"response": f"旧试答{index}"}]}
            for index, title in enumerate(("核对口径", "核对归因"))
        ]
        record["review"] = {"action_plan": legacy}
        Path(self.store.path).write_text(json.dumps([record]), encoding="utf-8")
        old_review = self.store.get(record["id"])["review"]
        actions = old_review["action_plan"]
        self.assertEqual(old_review["unmatched_practice"], legacy)
        self.assertFalse(any(item.get("attempts") for item in actions))
        self.assertEqual(len({item["id"] for item in actions}), 2)
        self.assertTrue(all(item["legacy_id"] == "shared" for item in actions))
        new = self.store.save_review(record["id"], {"action_plan": [{"action": "练习指标", "source_skill_ids": ["metrics_experiment"]}]})["review"]
        self.assertFalse(new["action_plan"][0].get("attempts"))
        self.assertEqual([item["attempts"] for item in new["unmatched_practice"]], [item["attempts"] for item in legacy])

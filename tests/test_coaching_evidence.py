"""Evidence ownership and practice recommendations through the workbench routes."""
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_api_contract as api
from core.interview_review import _normalise_review
from core.question_evidence import transcript_turns
from core.coaching_evidence import audit_coaching, practice_view
from core.growth_comparison import answer_comparisons, report_exchanges


QUESTION = "你会如何判断提醒策略是否上线？"
ALTERNATIVE = "你会怎样衡量售后服务？"
PROBE = "用户被打扰怎么办？"
ANSWER = "我会看报名率。我还会看关闭通知的比例。"
CLAIM = "当前回答仅关注单一转化指标，缺乏对产品整体健康度的考量。"


def raw_action(**fields):
    return {"action": "练习设置护栏", "reason": CLAIM, "priority": "高",
            "source_skill_ids": ["metrics_experiment"], **fields}


def question(text=QUESTION):
    return {"question": text, "skills": ["metrics_experiment"], "follow_up_questions": [PROBE],
            "next_practice": "复述原指标。"}


def review_for(answer, action, extra="", questions=None):
    return _normalise_review({"questions": questions or [question()], "action_plan": [action]},
                             transcript=f"面试官：{QUESTION}\n候选人：{answer}{extra}")


class SourceChecks(unittest.TestCase):
    def test_only_explicit_scores_on_the_rubric_are_kept(self):
        inputs = [{}, {"score": None}, {"score": "待评"}, {"score": True}, {"score": 3.5},
                  {"score": 0}, {"score": 7}, {"score": 1}, {"score": " 3 "}, {"score": 5.0}]
        raw = {"questions": [{**question(f"题目{i}"), "assessment": "候选人先说明了衡量方法。", **row} for i, row in enumerate(inputs)]}
        review = _normalise_review(raw)
        self.assertEqual([q["score"] for q in review["questions"]], [None] * 7 + [1, 3, 5])

    def test_categorical_assessments_have_counterevidence_in_their_own_exchange(self):
        for answer, metric in ((ANSWER, "关闭通知的比例"), ("再比较退款率和成交率。", "退款率"),
                               ("我把夜间唤醒量作为实验的保护性指标。", "夜间唤醒量")):
            with self.subTest(answer=answer):
                report = review_for(answer, raw_action())
                check = report["coaching_check"]
                self.assertEqual(check["status"], "counterevidence")
                self.assertEqual((check["source"]["line"], check["source"]["stage"]), (2, "first_answer"))
                self.assertIn(metric, check["source"]["quote"])
                self.assertIn(metric, check["practice"])
                self.assertIn("暂停", check["practice"])
                self.assertEqual(check["question_id"], report["questions"][0]["question_id"])
                self.assertNotEqual(report["questions"][0]["advice_id"], report["questions"][0]["coaching_practice"]["advice_id"])

    def test_framework_actions_reflect_the_local_decision_and_keep_archived_history(self):
        # The same framework title in four rounds used to produce one repeated exercise.
        cases = (("a-growth-r3", 8, "不知道后者会损失多少后续报名", "counterevidence", "可比", 11),
                 ("a-growth-r2", 13, "长期退订损失这一周看不到", "practice_refined", "长期退订损失", 16),
                 ("a-commercial-r1", 8, "超过八周的续费现在看不到", "practice_refined", "八周的续费", 11),
                 ("b-growth-r1", 8, "看分组后第二个自然日主动回来看活动详情的人数", "practice_refined", "主分析的分母", 11))
        for slug, opening, evidence, expected, decision, source_line in cases:
            with self.subTest(slug=slug):
                case = Path(__file__).resolve().parents[1] / "app/web/cases" / (slug + ".txt")
                transcript = case.read_text()
                turns = transcript_turns(transcript)
                title = next(t["text"] for t in turns if t["line"] == opening)
                qs = [{"question": t["text"]} for t in turns if t["speaker"] == "面试官"]
                # question_exchanges accepts only explicit named followups in their own block.
                for q in qs:
                    q["follow_up_questions"] = [t["text"] for t in turns if t["speaker"] == "面试官追问"]
                action = raw_action(action="建立实验护栏指标体系", reason="缺乏对长期影响的量化评估。",
                                    source_question=title, evidence=evidence)
                report = _normalise_review({"questions": qs, "action_plan": [action]}, transcript=transcript)
                saved = report["action_plan"][0]
                saved["attempts"] = [{"response": "以前的试答"}]
                for _ in range(2):
                    audit_coaching({"review": report, "transcript": transcript})
                    check = saved["coaching_check"]
                    self.assertEqual(check["status"], expected)
                    self.assertIn(decision, check["practice"])
                    self.assertEqual((check["source"]["role"], check["source"]["line"]), ("candidate", source_line))
                    self.assertIn(check["source"]["quote"], transcript.splitlines()[source_line - 1])
                    self.assertEqual(practice_view(saved)["action"], check["practice"])
                    self.assertEqual(report["coaching_check"], check)
                    self.assertEqual((saved["action"], saved["evidence"]), (action["action"], evidence))
                    self.assertEqual(saved["attempts"], [{"response": "以前的试答"}])

    def test_unowned_or_unresolved_steps_do_not_disprove_a_generic_action(self):
        words = "我会暂停扩量，把能接受多少退订事前约定，再用下一批流量验证。"
        for answer, supplement in (("我先检查报名人数。", "面试官追问：" + words),
                                   ("我先检查报名人数。", "候选人：别人说：“" + words + "”"),
                                   ("我先检查报名人数。", "候选人：" + words.replace("事前约定", "没法约定")),
                                   ("我先检查报名人数。", "候选人：暂停扩量要先征求意见。")):
            with self.subTest(supplement=supplement):
                action = raw_action(action="建立实验护栏指标体系", source_question=QUESTION, evidence=answer,
                                    reason="可以完善实验计划。")
                report = review_for(answer, action, "\n" + supplement)
                self.assertEqual(report["action_plan"][0]["coaching_check"]["status"], "cited")

    def test_hypotheses_have_no_counterevidence_from_other_questions_speakers_or_negation(self):
        for text, extra, reason, qs in (
            ("我没看投诉率。", "", CLAIM, [question()]),
            ("面试官说要看投诉率。", "", CLAIM, [question()]),
            ("我先看报名率。", f"\n面试官追问：{PROBE}我会看投诉率。", CLAIM, [question()]),
            ("我先看报名率。", f"\n面试官：{ALTERNATIVE}\n候选人：我会比较投诉率。", CLAIM, [question(), question(ALTERNATIVE)]),
            ("我先看报名率。", f"\n面试官追问：{PROBE}\n候选人：我会关注退订率。", "首答仅关注单一转化指标。", [question()]),
            (ANSWER, "", "没有给出护栏指标的阈值。", [question()]),
            (ANSWER, "", "回答不仅关注转化率。", [question()]),
            (ANSWER, "", "下次避免只关注单一转化指标。", [question()]),
        ):
            with self.subTest(text=text, reason=reason, extra=extra):
                check = review_for(text, raw_action(reason=reason, source_question=QUESTION),
                                   extra, qs)["action_plan"][0]["coaching_check"]
                self.assertEqual(check["status"], "unverified")

    def test_legacy_tag_must_locate_one_question_and_new_quote_must_belong_to_its_question(self):
        foreign = "我会跟踪投诉率。"
        extra = f"\n面试官：{ALTERNATIVE}\n候选人：{foreign}"
        for fields in ({}, {"source_question": QUESTION, "evidence": foreign}):
            report = review_for(ANSWER if not fields else "我先看报名率。",
                                raw_action(**fields), extra, [question(), question(ALTERNATIVE)])
            action = report["action_plan"][0]
            self.assertEqual(action["coaching_check"]["status"], "unverified")
            self.assertEqual(action["evidence"], "")

    def test_source_quote_carries_only_candidate_turn_and_grounded_suggestion_has_priority(self):
        raw = {"questions": [question()], "action_plan": [
            raw_action(reason="还有改进空间。", source_question=QUESTION, evidence=PROBE),
            raw_action(reason="补充指标的计算口径。", priority="中", source_question=QUESTION, evidence="我还会看关闭通知的比例。"),
        ]}
        review = _normalise_review(raw, transcript=f"面试官：{QUESTION}\n候选人：{ANSWER}\n面试官追问：{PROBE}")
        wrong, valid = review["action_plan"]
        self.assertFalse(wrong["is_primary"])
        self.assertTrue(valid["is_primary"])
        self.assertEqual(valid["coaching_check"]["source"],
                         {"line": 2, "stage": "first_answer", "role": "candidate", "quote": "我还会看关闭通知的比例。"})


    def test_verified_shared_step_uses_the_matching_turns_even_if_model_picks_different_supplements(self):
        quote = "我会随机分流，比较实验组和对照组。"
        prior = "我先比较上线前后。"
        later = "我还会检查两组上线前的构成。"
        def material(i, first, supplement):
            return report_exchanges({
                "id": str(i), "date": "2026-09-0" + str(i),
                "transcript": f"面试官：{QUESTION}\n候选人：{first}\n面试官追问：{PROBE}\n候选人：{supplement}",
                "review": {"questions": [{**question(), "evidence": quote}]},
            })[0]
        before, after = material(1, prior, quote), material(2, quote, later)
        sources = {item["source_id"]: item for item in (before, after)}
        misread = {"before": {"source_id": before["source_id"], "line": 4},
                   "after": {"source_id": after["source_id"], "line": 4},
                   "title": "样本构成", "interpretation": "两次补答的内容不同。", "next_step": "引导候选人讨论其他方案。"}
        for rows in ([], [misread]):
            result, = answer_comparisons(rows, sources)
            self.assertEqual([s["cited_line"] for s in result["sources"]], [4, 2])
            self.assertIn(quote, result["interpretation"])
            self.assertIn("首答主动", result["interpretation"])
            self.assertNotIn("引导候选人", result["next_step"])
        after["review_quote"] = None
        self.assertEqual(answer_comparisons([], sources), [])

    def test_no_progress_credit_for_declined_method_or_method_named_in_the_question(self):
        for q, answer, quote in (
            (QUESTION, "这个问题我真的不太清楚，也不知道怎么回答。", "这个问题我真的不太清楚，也不知道怎么回答。"),
            (QUESTION, "我不会随机分流和比较对照组。", "随机分流和比较对照组。"),
            ("你会如何随机分流和比较实验组？", "我会随机分流，比较实验组和对照组。", "我会随机分流，比较实验组和对照组。"),
        ):
            with self.subTest(q=q, answer=answer):
                records = [report_exchanges({
                    "id": str(i), "date": "2026-09-0" + str(i), "review": {"questions": [{**question(q), "evidence": quote}]},
                    "transcript": (f"面试官：{q}\n候选人：先看整体。\n面试官追问：{PROBE}\n候选人：{answer}"
                                   if i == 1 else f"面试官：{q}\n候选人：{answer}"),
                })[0] for i in (1, 2)]
                sources = {s["source_id"]: s for s in records}
                proposed = {"before": {"source_id": records[0]["source_id"], "line": 4},
                            "after": {"source_id": records[1]["source_id"], "line": 2},
                            "title": "独立回答", "interpretation": "这次主动提出对照组。", "next_step": "继续按刚才的办法回答。"}
                self.assertEqual(answer_comparisons([proposed], sources), [])



class PracticeRoutes(unittest.TestCase):
    def setUp(self):
        contract = api.ApiContractTests()
        contract.setUp()
        self.addCleanup(contract.tearDown)
        self.request = contract.request

    def make_review(self, date, material, raw):
        code, response = self.request("POST", "/api/interviews", {
            "company": "合成练习", "role": "产品经理", "round_name": "业务面试", "date": date, "transcript": material,
        })
        self.assertEqual(code, 201)
        path = "/api/interviews/" + response["interview"]["id"]
        model = Mock()
        model.model = "test"
        model.provider_name = "deterministic-test"
        model.complete.return_value = json.dumps(raw, ensure_ascii=False)
        with patch.object(api.web_app, "build_model", return_value=model):
            code, response = self.request("POST", path + "/review", {})
        self.assertEqual(code, 200, response)
        return path, response["interview"]["review"]

    def test_corrected_and_legacy_practice_stay_separate_across_read_validation_and_report(self):
        path, result = self.make_review("2026-09-01", f"面试官：{QUESTION}\n候选人：{ANSWER}",
                                        {"questions": [question()], "action_plan": [raw_action()]})
        old_action = result["action_plan"][0]
        self.assertEqual(old_action["reason"], CLAIM)
        q = result["questions"][0]
        entry = f"{path}/questions/{q['question_id']}/attempts"
        for advice, response in [(q["advice_id"], "旧试答"), (q["coaching_practice"]["advice_id"], "给出决策条件")]:
            self.assertEqual(self.request("POST", entry, {"advice_id": advice, "response": response})[0], 200)
        self.assertEqual(self.request("POST", entry, {"advice_id": "unrelated", "response": "不要串题"})[0], 404)
        current = self.request("GET", path)[1]["interview"]["review"]
        self.assertEqual(current["coaching_check"], result["coaching_check"])
        self.assertEqual([a["advice"] for a in current["questions"][0]["attempts"]],
                         [q["next_practice"], q["coaching_practice"]["practice"]])
        self.make_review("2026-09-03", f"面试官：{ALTERNATIVE}\n候选人：先理解投诉原因。",
                         {"questions": [question(ALTERNATIVE)]})
        model = Mock()
        model.complete.return_value = "{}"
        with patch.object(api.web_app, "build_model", return_value=model):
            code, response = self.request("POST", "/api/growth-report", {})
            self.assertEqual(code, 200, response)
        self.assertNotIn(CLAIM, model.complete.call_args.args[0])
        memory = response["memory"]
        self.assertEqual(memory["open_actions"][0]["action"], q["coaching_practice"]["practice"])
        self.assertEqual(memory["validation_summary"]["supported"], 0)
        next_up = response["report"]["priority_training"][0]
        self.assertEqual(next_up["coaching_check"]["source"]["line"], 2)
        self.assertEqual(next_up["action"], q["coaching_practice"]["practice"])
        self.assertNotIn(CLAIM, str(response))
        code, response = self.request("PUT", path, {
            "company": "合成练习", "role": "产品经理", "transcript": f"面试官：{QUESTION}\n候选人：我没有记录负反馈。",
        })
        self.assertEqual(code, 200, response)
        stale = response["interview"]["review"]
        self.assertNotIn("coaching_check", stale)
        self.assertEqual(stale["action_plan"][0]["coaching_check"], {"status": "unverified"})
        self.assertNotIn("coaching_practice", stale["questions"][0])
        self.assertEqual(len(stale["questions"][0]["attempts"]), 2)
        self.assertEqual(self.request("POST", entry, {"advice_id": q["coaching_practice"]["advice_id"],
                                                      "response": "旧建议已过期"})[0], 404)

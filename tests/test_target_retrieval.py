"""Historical training references are selected from evidence, before prompt truncation."""

import json
import unittest
from unittest.mock import patch

import test_api_contract as api
from core.action_validation import historical_action_targets, prior_interviews


OPENING = "怎么检验活动带来的增量？"
ANSWER = "我比较了上线前后的报名量。"
ACTION = "给出同期对照组与分组方式"


def record(day, question=OPENING, answer=ANSWER, action=ACTION):
    return {
        "id": f"interview-{day}", "company": "甲公司", "role": "增长产品经理",
        "date": f"2026-09-{day:02d}",
        "transcript": f"面试官：{question}\n候选人：{answer}",
        "review": {
            "questions": [{"question": question, "evidence": answer, "assessment": "本题给出了具体比较过程。"}],
            "action_plan": [{"id": f"exercise-{day}", "source_question": question,
                             "action": action, "evidence": answer}],
        },
    }


def schedule(day):
    return record(day, f"项目{day}上线前如何管理排期？", f"我和研发协调了第{day}期的发布日程。", "解释排期风险")


class TargetRetrievalTests(unittest.TestCase):
    def test_review_sends_a_relevant_old_target_and_stores_only_references(self):
        fixture = api.ApiContractTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        first = record(1)
        fixture.interviews.replace_all([first] + [schedule(i) for i in range(2, 10)])
        code, data = fixture.request("POST", "/api/interviews", {
            "company": "乙公司", "role": "搜索策略经理", "date": "2026-09-10",
            "transcript": f"面试官：{OPENING}\n候选人：我会随机分组比较报名率。",
        })
        self.assertEqual(code, 201, data)
        path = "/api/interviews/" + data["interview"]["id"]
        with patch.object(api.web_app, "build_model") as provider:
            # The model cannot forge the retrieval trace, or validate an action merely by reading it.
            model = provider.return_value
            model.complete.return_value = json.dumps({"memory_retrieval": {"candidate_count": 999},
                "questions": [{"question": OPENING, "evidence": "我会随机分组比较报名率。", "assessment": "首答说明了分组方式。"}]})
            code, data = fixture.request("POST", path + "/review", {})
        self.assertEqual(code, 200, data)
        prompt = model.complete.call_args_list[0].args[0]
        received, = json.loads(prompt.rsplit("evidence for this interview):\n", 1)[1])["action_targets"]
        self.assertEqual(received["interview_id"], first["id"])
        self.assertEqual(received["source"]["quote"], ANSWER)
        review = fixture.request("GET", path)[1]["interview"]["review"]
        self.assertFalse(review["action_checks"])
        trace = review["memory_retrieval"]
        self.assertEqual((trace["candidate_count"], trace["selected_count"], trace["limit"]), (9, 1, 8))
        self.assertEqual(trace["purpose"], "reference_only")
        ref, = trace["selected"]
        self.assertEqual(ref, {
            "target_key": received["target_key"], "action_id": received["action_id"], "interview_id": first["id"],
            "date": first["date"], "reason": "exact_question", "line": 1, "sent_to_model": True,
        })

    def test_rewordings_can_match_question_answer_or_criteria_across_companies(self):
        old = record(1)
        old["review"]["action_plan"][0]["success_criteria"] = ["说明两组如何分配"]
        pool = [old] + [schedule(i) for i in range(2, 10)]
        for question, answer, kind, line in [
            ("推送活动有无增量？", "我需要检查留存。", "question_overlap", 1),
            ("这个策略值得扩大吗？", "我会先随机留出同期对照组。", "answer_overlap", 2),
            ("如何分配这两组？", "我需要回头核对。", "question_overlap", 1),
        ]:
            with self.subTest(question=question):
                current = dict(record(10, question, answer), company="乙公司", role="搜索策略经理")
                trace = {}
                first, = historical_action_targets(prior_interviews(pool, current), transcript=current["transcript"], trace=trace)
                self.assertEqual(first["interview_id"], old["id"])
                hit, = trace["selected"]
                self.assertEqual((hit["reason"], hit["line"], hit["sent_to_model"]), (kind, line, False))

    def test_budget_covers_distinct_questions_before_additional_matches(self):
        many = [record(i) for i in range(2, 12)]
        earlier = schedule(1)
        current = record(12)["transcript"] + "\n" + earlier["transcript"]
        selected = historical_action_targets([earlier] + many, transcript=current)
        self.assertEqual(len(selected), 8)
        self.assertEqual([t["interview_id"] for t in selected[:3]], ["interview-11", "interview-1", "interview-10"])
        self.assertEqual(historical_action_targets(many, transcript=current, limit=0), [])

    def test_incidental_word_overlap_and_post_interview_notes_do_not_claim_a_match(self):
        # “判断” and “来的” also occur in an unrelated commercial exercise. The rest
        # of the question, including unfamiliar words, needs to count against it.
        old = record(1, "假设现在只验证月付，和原来的年付怎么比？", "我会比较两组的现金流。",
                     "在八周观察期结束后，你将通过哪些关键指标来判断月付模式是否具备长期财务可持续性？")
        candidates = [old, schedule(2)]
        transcript = ("面试官：怎么判断次日留存的增长是这次改版带来的？\n候选人：还需要验证。"
                      "\n【面后速记】\nQ: 假设现在只验证月付，和原来的年付怎么比？\nA: 现在才想起来。")
        trace = {}
        only, = historical_action_targets(candidates, transcript=transcript, trace=trace)
        self.assertEqual((only["interview_id"], trace["selected"][0]["reason"]), ("interview-2", "recent"))

    def test_eligibility_comes_before_ranking_and_recent_fallback_is_explicit(self):
        current = record(7)
        pool = [
            schedule(1), schedule(2), dict(record(3), review_stale=True),
            dict(record(4), transcript=""), dict(record(5), material_source="practice"),
            dict(record(6), date=""), record(7), record(8),
        ]
        pool.append(dict(record(9), date=current["date"]))
        eligible = prior_interviews(pool, current)
        trace = {}
        recent, = historical_action_targets(eligible, transcript=current["transcript"], trace=trace)
        self.assertEqual(trace["candidate_count"], 2)
        self.assertEqual(recent["interview_id"], "interview-2")
        ref, = trace["selected"]
        self.assertEqual((ref["reason"], ref["line"]), ("recent", None))
        self.assertEqual(historical_action_targets(eligible, transcript="个人备忘，等待整理。"), [])

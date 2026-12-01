"""Round-trip the workbench review and practice endpoints with synthetic records."""
import json
from contextlib import ExitStack
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import web_app
from core.interview_store import InterviewStore
from core.memory_override_store import MemoryOverrideStore
from core.research_store import ResearchStore
from core.question_evidence import candidate_quote, question_exchanges, transcript_turns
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

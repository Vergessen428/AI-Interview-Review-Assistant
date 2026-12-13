"""Check the same originals that the local workbench offers for download and import."""
import json
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

from app.core.question_evidence import question_exchanges, transcript_turns


class PracticeMaterialTests(unittest.TestCase):
    def test_each_download_contains_distinct_interviewer_and_candidate_exchanges(self):
        root = Path(__file__).resolve().parents[1] / "app" / "web" / "cases"
        cases = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
        examples = json.loads((root / "general.json").read_text(encoding="utf-8"))
        general_ids = {item["id"] for item in examples}
        self.assertEqual(len(cases), 5)
        self.assertEqual(len(examples), 2)
        cases.extend(examples)
        ids = [case["id"] for case in cases]
        self.assertEqual(len(set(ids)), 7)
        self.assertEqual({path.stem for path in root.glob("*.txt")}, set(ids))
        groups = Counter((c["company"], c["role"], c["team"]) for c in cases)
        self.assertEqual(sorted(groups.values()), [1, 1, 1, 1, 3])
        for case in cases:
            with self.subTest(case=case["id"]):
                date.fromisoformat(case["date"])
                self.assertTrue(case["job_description"].strip())
                transcript = (root / (case["id"] + ".txt")).read_text(encoding="utf-8")
                self.assertLessEqual(len(transcript), 32000)
                turns = transcript_turns(transcript)
                questions = [{"question": t["text"]} for t in turns if t["speaker"] == "面试官"]
                general = case["id"] in general_ids
                self.assertEqual(len(questions), 2 if general else 5)
                reference = (root / "reviews" / (case["id"] + ".md")).read_text(encoding="utf-8")
                self.assertIn(transcript.strip(), reference)
                self.assertIn(case["job_description"], reference)
                self.assertEqual("## 六项能力" in reference, not general)
                self.assertIn("## 岗位要求覆盖", reference)
                exchanges = question_exchanges(transcript, questions)
                self.assertTrue(all(any(t["stage"] == "first_answer" for t in ex) for ex in exchanges))
                self.assertTrue(any(t["stage"] == "follow_up" for ex in exchanges for t in ex))

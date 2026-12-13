"""Source-level smoke checks for the static demo and browser wiring."""

from collections import Counter
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile

from scripts.bundle_static_demo import build_html, build_kit
from scripts.export_static_sample import casebook_fixture, static_fixture
from scripts.static_demo_http_smoke import LocalAssetParser


ROOT = os.path.dirname(os.path.dirname(__file__))


def read(*parts):
    with open(os.path.join(ROOT, *parts), "r", encoding="utf-8") as handle:
        return handle.read()


class StaticDemoSmokeTests(unittest.TestCase):
    def test_static_host_asset_manifest_is_self_contained(self):
        html = read("static_demo", "index.html")
        parser = LocalAssetParser()
        parser.feed(html)
        self.assertEqual(set(parser.assets), {
            "./styles.css", "./compare.css", "./leaf.svg", "./casebook.js", "./sample_review.js",
            "./demo_data.js", "./compare.js", "./app.js", "./practice.js", "./materials.js",
        })
        for asset in parser.assets:
            self.assertRegex(asset, r"^\./[\w-]+\.(js|css|svg)$")
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "static_demo", asset)), asset)
        self.assertIn('url("./autumn.svg")', read("static_demo", "styles.css"))
        for source in ("casebook", "demo_data", "sample_review", "compare"):
            self.assertLess(parser.assets.index("./" + source + ".js"), parser.assets.index("./app.js"))
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("unsafe-inline", html)

    def test_single_file_uses_local_assets_and_content_hashes(self):
        html = build_html()
        self.assertNotRegex(html, r'<script src=|<link rel="stylesheet"|url\("\./')
        self.assertIn("img-src data:", html)
        self.assertNotIn("unsafe-inline", html)
        for kind in ("script", "style"):
            blocks = re.findall(f"<{kind}>(.*?)</{kind}>", html, re.S)
            self.assertTrue(blocks)
            for block in blocks:
                digest = base64.b64encode(hashlib.sha256(block.encode()).digest()).decode()
                self.assertIn("'sha256-" + digest + "'", html)

    def test_practice_kit_is_a_clean_runnable_copy_with_no_local_data(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "kit.zip"
            html = build_html()
            build_kit(output, html)
            with zipfile.ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(len(set(archive.namelist())), len(archive.namelist()))
                for name in archive.namelist():
                    self.assertTrue(name.startswith("Interview-Coach/"))
                    self.assertNotRegex(name, r"(?:/data/|/\.env|/\.\./|/\.git|\.jsonl|/local_notes/)")
                self.assertTrue(archive.getinfo("Interview-Coach/启动练习.command").external_attr >> 16 & 0o100)
                archive.extractall(temp)
            root = Path(temp) / "Interview-Coach"
            self.assertEqual((root / "Interview-Coach.html").read_text(encoding="utf-8"), html)
            # Run the extracted modules in a fresh interpreter without the repository on its path.
            run = subprocess.run(
                [sys.executable, "-B", "-c",
                 "from app import web_app as app; app.seed_demo_data(); "
                 "print(len(app.STORE.workspace()['applications']), len(app.STORE.list()))"],
                cwd=root, env={"APP_DEMO_MODE": "0", "APP_PRACTICE_WORKSPACE": "1", "PYTHONUTF8": "1"},
                capture_output=True, text=True, check=True, timeout=15)
            self.assertEqual(run.stdout.strip(), "5 7")
            self.assertTrue((root / "app/data/practice/interviews.json").is_file())
            self.assertFalse((root / "app/data/interviews.json").exists())

    def test_five_round_export_binds_questions_rubric_and_practice_to_source_lines(self):
        asset = read("static_demo", "casebook.js")
        data = json.loads(asset.split("window.AUTUMN_CASEBOOK = ", 1)[1].rstrip().removesuffix(";"))
        self.assertEqual(data, casebook_fixture(), "Run python3 -B scripts/export_static_sample.py")
        rows = data["rounds"]
        self.assertEqual(len({r["id"] for r in rows}), 5)
        self.assertEqual(sorted(Counter(r["application_id"] for r in rows).values()), [1, 1, 3])
        self.assertEqual({r["id"] for r in rows}, {r["id"] for r in data["memory"]["timeline"]})
        observed, missing = 0, 0
        for r in rows:
            self.assertEqual(len(r["questions"]), 5)
            self.assertEqual(len({q["question_id"] for q in r["questions"]}), 5)
            self.assertEqual(len({q["advice_id"] for q in r["questions"]}), 5)
            self.assertEqual(len(r["skills"]), 6)
            self.assertGreater(r["review_quality"]["evidence_coverage"], .4)
            self.assertIsNotNone(r["score_summary"]["coach_score"])
            lines = r["transcript"].splitlines()

            def check(ref, turns):
                self.assertEqual(ref["role"], "candidate")
                self.assertIn(ref["quote"], lines[ref["line"] - 1])
                self.assertTrue(any(t["line"] == ref["line"] and t["role"] == ref["role"]
                                    and ref["quote"] in t["text"] for t in turns))

            all_turns = [t for q in r["questions"] for t in q["turns"]]
            for q in r["questions"]:
                self.assertEqual(q["turns"][0]["text"], q["question"])
                self.assertEqual(q["turns"][1]["stage"], "first_answer")
                check(q["evidence_source"], q["turns"])
            practice = r["practice"]
            target = next(q for q in r["questions"] if q["question_id"] == practice["question_id"])
            check(practice["source"], target["turns"])
            for item in r["jd_coverage"] + r["strengths"] + r["gaps"]:
                check(item["evidence_source"], all_turns)
            for skill in r["skills"]:
                self.assertEqual(sum(d["weight"] for d in skill["dimensions"]), 100)
                self.assertEqual(len(skill["dimensions"]), 4)
                check(skill["evidence_source"], all_turns)
                for dim in skill["dimensions"]:
                    if dim.get("score") is None:
                        self.assertFalse(dim.get("evidence_source"))
                        self.assertNotEqual(dim["status"], "observed")
                        missing += 1
                        continue
                    check(dim["evidence_source"], all_turns)
                    self.assertIn(dim["score"], range(1, 6))
                    observed += 1
        self.assertEqual((observed, missing), (101, 19))
        screening = data["research"]["screening"]
        self.assertEqual(screening["recommendation"], "needs_review")
        self.assertEqual(screening["recency_status"], "unknown")

    def test_three_round_story_and_unrelated_interviews_are_time_bounded(self):
        original = casebook_fixture()
        changes = original["memory"]["interview_changes"]
        first, second, third, fourth, fifth = [r["id"] for r in original["rounds"]]
        self.assertFalse(changes.get(first))
        actual = {(item["before"]["stage"], item["after"]["stage"], item["status"])
                  for item in changes[second] if item.get("after")}
        self.assertEqual(actual, {("supplement", "first_answer", "first_answer"),
                                  ("first_answer", "first_answer", "recurring"),
                                  ("first_answer", "first_answer", "unverified")})
        resolved = next(item for item in changes[third] if item["status"] == "first_answer")
        self.assertEqual([ref["interview_id"] for ref in resolved["past_sources"]], [first, second])
        self.assertEqual([t["stage"] for t in resolved["after"]["turns"]],
                         ["question", "first_answer", "follow_up", "supplement"])
        for later in (fourth, fifth):
            self.assertTrue(changes[later])
            self.assertTrue(all(item["status"] == "unverified" for item in changes[later]))
        task = original["rounds"][1]["questions"][1]["exercise"]
        self.assertEqual([o["status"] for o in task["choices"]],
                         ["example_retry", "example_correct", "example_retry"])

    def test_deployment_contracts_match_current_entrypoints(self):
        render = read("render.yaml")
        dockerfile = read("Dockerfile")
        workflow = read(".github", "workflows", "test.yml")
        hf_readme = read("static_demo", "README.md")
        root_readme = read("README.md")

        self.assertIn("startCommand: \"python3 -B app/web_app.py --host 0.0.0.0 --port $PORT\"", render)
        self.assertIn("healthCheckPath: /healthz", render)
        self.assertIn('CMD ["python3", "-B", "app/web_app.py", "--host", "0.0.0.0", "--port", "7860"]', dockerfile)
        self.assertIn("EXPOSE 7860", dockerfile)
        self.assertIn("python -m app.core.evaluation_harness", workflow)
        self.assertIn("scripts/static_demo_http_smoke.py", workflow)
        self.assertIn("sdk: static", hf_readme)
        self.assertIn("https://huggingface.co/spaces/", root_readme)
        self.assertIn("## 界面预览", root_readme)
        self.assertIn("岗位 JD / 简历 / 公开面经", root_readme)
        self.assertIn("下面四张图对应一次完整的使用路径", root_readme)
        self.assertNotIn("flowchart TD", root_readme)
        self.assertIn("docs/design/DEMO_WALKTHROUGH.md", root_readme)
        self.assertIn("APP_PRACTICE_WORKSPACE=1", root_readme)
        for filename in (
            "three-round-replay.png",
            "score-evidence.png",
            "practice-workbench.png",
            "01-review-workspace.png",
            "02-review-output.png",
            "03-research-library.png",
            "04-growth-report.png",
        ):
            self.assertIn(f"docs/screenshots/{filename}", root_readme)
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", "screenshots", filename)))

    def test_static_interactions_run_locally_without_api_emulation_or_storage(self):
        view = read("static_demo", "app.js")
        materials = read("static_demo", "materials.js")
        practice = read("static_demo", "practice.js")
        for script in (view, materials, practice, read("static_demo", "compare.js")):
            self.assertNotRegex(script, r"\b(?:fetch\s*\(|window\.fetch|XMLHttpRequest|localStorage|sessionStorage)")
        self.assertIn("本页不调用模型", view)
        self.assertIn("预置问题", materials)
        self.assertIn("面试结果（自报，可选）", materials)
        self.assertIn("自报结果不作为招聘预测", materials)
        self.assertIn("不自动给文字打分", practice)
        self.assertIn("question.advice_id", practice)
        self.assertIn("new Map()", practice)
        self.assertIn("relevance_breakdown", materials)
        self.assertIn("核对", materials)
        self.assertIn("待确认 · 不可引用", materials)

    def test_review_input_is_single_transcript_surface_and_no_redaction_toggle(self):
        for folder in ("app", "static_demo"):
            html = read(folder, "web", "index.html") if folder == "app" else read(folder, "materials.js")
            fields = re.findall(r'<textarea\b[^>]*\bname="transcript"[^>]*>', html)
            self.assertEqual(len(fields), 1, folder)
            self.assertNotRegex(fields[0], r'\s(?:readonly|disabled)\b')
            self.assertRegex(html, r'<input\b(?=[^>]*\bid="transcript-file")(?=[^>]*\btype="file")[^>]*>')
            if folder == "app":
                for pane, target in (("material", "interview-form"), ("report", "review-panel")):
                    self.assertRegex(html, rf'<button\b(?=[^>]*data-review-pane="{pane}")(?=[^>]*aria-controls="{target}")[^>]*>')
                    self.assertIn(f'id="{target}"', html)
            self.assertNotIn('id="redact-company"', html)
            if folder == "app":
                self.assertRegex(html, r'<label\b[^>]*id="historical-notes"[^>]*hidden[^>]*>.*?name="personal_notes"')
            else:
                self.assertEqual(html.count('<textarea name="personal_notes"'), 1)
                self.assertIn("面后速记 · 不评分", html)

    def test_dynamic_jd_flow_passes_analysis_and_auto_ingests_sources(self):
        app = read("app", "web", "app.js")
        self.assertIn("jd_analysis: app.jdAnalysis", app)
        self.assertIn("job_description: field('job_description').value", app)
        self.assertIn("autoSearchFromJd", app)
        self.assertIn("data.persisted || data.collected", app)
        self.assertIn("persist_agent_candidates", read("app", "web_app.py"))
        self.assertEqual(app.count("function renderDiscovery("), 1)
        self.assertIn("reconcile_research_context", read("app", "web_app.py"))
        self.assertIn("renderTaskStatus", app)
        self.assertIn("/api/tasks/", app)
        self.assertIn("/api/tasks/${task.id}/cancel", app)
        self.assertIn("标题、链接、正文和查询元数据已回填", app)
        self.assertIn("公开页正文不足，请补充原帖摘录", app)
        self.assertIn("job_description: field('job_description').value", app)

    def test_demo_review_has_all_six_skills_and_calibrated_summary(self):
        asset = read("static_demo", "sample_review.js")
        _, payload = asset.split("window.AUTUMN_SAMPLE_REVIEW = ", 1)
        exported = json.loads(payload.rstrip().removesuffix(";"))
        self.assertEqual(exported, static_fixture(), "Refresh the static export when its source changes.")
        record, memory = exported["interview"], exported["memory"]
        self.assertEqual([entry["interview_id"] for entry in memory["audit"]["inputs"]], [record["id"]])
        self.assertEqual((memory["scope"], memory["reviewed_interviews"], memory["stage"]), ("practice", 1, "cold_start"))
        self.assertTrue(all(v["status"] == "pending" for v in memory["recent_validations"]))
        self.assertFalse(any(item["status"] == "recurring" for item in memory["recurring_gaps"]))
        self.assertTrue(all(item["source_interview_id"] == record["id"] for item in record["review"]["action_plan"]))
        self.assertEqual(len(record["review"]["skill_diagnosis"]), 6)
        self.assertGreater(record["review"]["review_quality"]["evidence_coverage"], .4)

    def test_search_controls_explain_preview_vs_agent_ingest(self):
        dynamic = read("app", "web", "app.js")
        for marker in ("仅搜索候选预览", "Agent 自动调研并收录", "jd_analysis: app.jdAnalysis",
                       "async: true", "waitForTask(accepted.task", "meta.mode === 'public_discovery_with_bounded_fetch'"):
            self.assertIn(marker, dynamic)
        playback = read("static_demo", "materials.js")
        for marker in ("搜索预览", "Agent 调研", "本页不联网", "停止收录", "出题"):
            self.assertIn(marker, playback + read("static_demo", "demo_data.js"))

    def test_responsive_and_lifecycle_controls_exist(self):
        css = read("static_demo", "styles.css")
        dynamic_html = read("app", "web", "index.html")
        self.assertIn('id="task-status"', dynamic_html)
        self.assertIn('id="cancel-task"', dynamic_html)
        self.assertIn('id="export-data"', dynamic_html)
        self.assertIn('id="clear-transcripts"', dynamic_html)
        self.assertIn('id="retention-preview"', dynamic_html)
        self.assertIn('id="retention-apply"', dynamic_html)
        self.assertIn("retention_days", read("app", "web_app.py"))
        self.assertIn("research-screening", read("app", "web", "app.js"))
        self.assertIn("research-screening", read("static_demo", "materials.js"))
        self.assertIn("provenanceLabel", read("app", "web", "app.js"))
        self.assertIn("ensureJdResearchForQuestions", read("app", "web", "app.js"))
        self.assertIn("research_meta", read("app", "web", "app.js"))
        self.assertIn("note-research-meta", read("static_demo", "styles.css"))
        self.assertIn("provenance-badge", read("app", "web", "styles.css"))
        self.assertIn("outcome-feedback", read("app", "web", "styles.css"))
        self.assertIn("score-summary-outcome", read("app", "web", "app.js"))
        self.assertIn("renderOutcomeFeedback", read("app", "web", "app.js"))
        self.assertIn("question_leads", read("app", "web", "app.js"))
        self.assertIn("下一场验证", read("app", "web", "app.js"))
        self.assertIn("completed_at", read("app", "web", "app.js"))
        self.assertIn("下一场验证", read("static_demo", "materials.js"))
        self.assertIn("pre_test", read("app", "core", "interview_store.py"))
        self.assertIn("/api/growth-memory/replay", read("app", "web_app.py"))
        self.assertIn("override_events", read("app", "web_app.py"))
        self.assertIn("appendMemoryAudit", read("app", "web", "app.js"))
        self.assertIn("/api/memory/overrides/audit/", read("app", "web", "app.js"))
        self.assertIn("撤销", read("app", "web", "app.js"))
        self.assertIn("/api/memory/overrides/audit", read("app", "web_app.py"))
        self.assertIn("revert_event", read("app", "core", "memory_override_store.py"))
        self.assertIn("/api/recovery", read("app", "web_app.py"))
        self.assertIn("recovery_required", read("app", "core", "data_lifecycle.py"))
        self.assertIn('"audit"', read("app", "core", "growth_memory.py"))
        self.assertIn("@media", css)
        self.assertIn("grid-template-columns", css)

    def test_browser_smoke_is_pinned_and_covers_runtime_contract(self):
        workflow = read(".github", "workflows", "test.yml")
        script = read("scripts", "browser_demo_smoke.mjs")
        self.assertIn("browser-smoke:", workflow)
        self.assertIn("playwright@1.52.0", workflow)
        self.assertIn("playwright install --with-deps chromium", workflow)
        self.assertIn("node scripts/browser_demo_smoke.mjs", workflow)
        for marker in (
            "#visit-slider",
            "verifyGrowth",
            "verifyCasebook",
            "xiaohongshu",
            "#agent-trace",
            "#note-questions-panel .note-question",
            "bundle_static_demo.py",
            "scrollWidth",
            "static-demo-mobile",
        ):
            self.assertIn(marker, script)

    def test_documentation_screenshots_are_real_png_assets(self):
        for filename in (
            "01-review-workspace.png",
            "02-review-output.png",
            "03-research-library.png",
            "04-growth-report.png",
        ):
            path = os.path.join(ROOT, "docs", "screenshots", filename)
            with open(path, "rb") as handle:
                payload = handle.read(32)
            self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"), filename)
            self.assertGreater(len(payload), 8, filename)

    def test_sensitive_information_warning_is_non_blocking_and_synced(self):
        dynamic_html = read("app", "web", "index.html")
        static_html = read("static_demo", "materials.js")
        for html in (dynamic_html, static_html):
            self.assertIn('id="sensitive-warning"', html)
            self.assertIn('aria-live="polite"', html)
        dynamic_app = read("app", "web", "app.js")
        static_app = read("static_demo", "materials.js")
        for app in (dynamic_app, static_app):
            self.assertIn("可能包含敏感信息", app)
            self.assertIn("SENSITIVE_PATTERNS", app)
            self.assertIn("此提示不代表完整脱敏", app)
        self.assertIn("updateSensitiveWarning();", dynamic_app)
        self.assertIn("updateSensitiveWarning();", static_app)
        self.assertIn("可能包含敏感信息提示", read("README.md"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

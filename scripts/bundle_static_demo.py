"""Package only the self-contained, public demo assets for an offline browser."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
STATIC_ROOT = ROOT / "static_demo"


def build_html():
    """Inline local resources. Preserve a deny-by-default CSP, even under file://."""
    html = (STATIC_ROOT / "index.html").read_text(encoding="utf-8")
    policies = {"style": [], "script": []}

    def image(match):
        data = (STATIC_ROOT / match[1]).read_bytes()
        return "data:image/svg+xml;base64," + base64.b64encode(data).decode("ascii")

    def inline(match):
        name = match[1]
        content = (STATIC_ROOT / name).read_text(encoding="utf-8")
        tag = "style" if name.endswith(".css") else "script"
        if tag == "style":
            content = re.sub(r"\./([\w-]+\.svg)", image, content)
        else:
            content = re.sub(r"(?i)</script", r"<\/script", content)
        digest = hashlib.sha256(content.encode("utf-8")).digest()
        policies[tag].append("'sha256-" + base64.b64encode(digest).decode("ascii") + "'")
        return f"<{tag}>{content}</{tag}>"

    html = re.sub(r"\./([\w-]+\.svg)", image, html)
    html = re.sub(r'<link rel="stylesheet" href="\./([\w-]+\.css)">', inline, html)
    html = re.sub(r'<script src="\./([\w-]+\.js)"></script>', inline, html)
    for tag, sources in policies.items():
        directive = f"{tag}-src 'self'"
        if directive not in html or not sources:
            raise ValueError("Missing local demo resources or CSP policy for " + tag)
        html = html.replace(directive, f"{tag}-src " + " ".join(sources))
    html = html.replace("img-src 'self' data:", "img-src data:")
    if re.search(r'(?:src|href)="\./|url\("\./', html):
        raise ValueError("Some assets still depend on the static server")
    return html


# Never recursively package a checkout. It can contain .env, transcripts,
# browser screenshots, backups and an already-used practice workspace.
def kit_paths():
    yield "app/web_app.py"
    for name in """
        __init__ action_evidence action_validation target_retrieval memory_context applications audio_transcription coaching_evidence coaching_mode
        conversion_formula data_lifecycle data_retention demo_interview demo_scoring
        general_examples growth_comparison growth_memory growth_practice interview_review interview_store
        local_store memory_override_store model_provider models multipart operational_log
        pm_skills practice_cases practice_feedback practice_replay probe_scope question_evidence
        question_revisit research_grounding research_store resume_store review_identity
        round_changes score_evidence task_store
    """.split():
        yield f"app/core/{name}.py"
    for name in """
        app.js case-import.js coach-drills.js coach-workshop.js coach.css home.css index.html interview-changes.js material-drafts.js
        question-revisit.js review-sources.js styles.css workspace-desk.jpg cases/catalog.json cases/general.json
    """.split():
        yield f"app/web/{name}"
    catalog = json.loads((ROOT / "app/web/cases/catalog.json").read_text(encoding="utf-8"))
    catalog.extend(json.loads((ROOT / "app/web/cases/general.json").read_text(encoding="utf-8")))
    for case in catalog:
        key = case["id"]
        if not re.fullmatch(r"[a-z0-9-]+", key):
            raise ValueError("Invalid practice case id")
        yield f"app/web/cases/{key}.txt"
        yield f"app/web/cases/reviews/{key}.md"
    for name in """
        index.html app.js autumn.svg casebook.js compare.css compare.js demo_data.js
        leaf.svg materials.js practice.js sample_review.js styles.css
    """.split():
        yield f"static_demo/{name}"


START_MAC = """#!/bin/sh
set -eu
cd "$(dirname "$0")"
export APP_DEMO_MODE=0 APP_PRACTICE_WORKSPACE=1 APP_DATA_DIR="$PWD/app/data"
echo "启动成功后，请在浏览器打开 http://127.0.0.1:8777/ 。在此窗口按 Control+C 停止。"
exec python3 -B app/web_app.py --host 127.0.0.1 --port 8777
"""

READ_ME = """面试教练 · 跨岗位练习与面试复盘

看演示
解压后双击 Interview-Coach.html，用浏览器打开。无需网络或模型密钥。
先看两家公司怎样追问同一种决策，再选运营、项目交付或技术题练一次。三轮回放保留了原题和追问。点「换个条件再答」，练习分组时点改变后怎样选分母。
单文件中的五场面试都是合成练习，评语来自历史 Gemini 复盘。演示页刷新后清空试答。

保存自己的练习
需要 Python 3，建议 3.12。在 Mac 上双击「启动练习.command」，或在解压目录运行
APP_DEMO_MODE=0 APP_PRACTICE_WORKSPACE=1 python3 -B app/web_app.py --host 127.0.0.1 --port 8777
启动成功后打开 http://127.0.0.1:8777/ ，在首页点「开始试答」。通过「换个训练主题」可以自选情境。终端按 Control+C 停止。
工作台还收录技术支持和客户成功两场通用面试，评语为编写的合成示例。打开产品经理二面或三面，点「查看与本场相关的旧练习」可回看原话。现场问答和面后回忆分开保存，速记不会计入评分。
下次在同一目录启动即可继续。这个版本没有附带模型密钥，查看历史复盘和试答无需密钥。

请保留原始压缩包。工作台启动后会把你的练习保存在 app/data/practice/ 下。
转发时请发送原始压缩包或单文件演示，避免把自己使用过的目录直接发给别人。
"""


def build_kit(output, document):
    """Deliver the same offline file and a clean, restartable loopback workspace."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w") as archive:
        def add(name, body, executable=False):
            info = zipfile.ZipInfo("Interview-Coach/" + name)
            info.create_system = 3
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            archive.writestr(info, body, compress_type=zipfile.ZIP_DEFLATED)

        add("Interview-Coach.html", document)
        add("先读我.txt", READ_ME)
        add("启动练习.command", START_MAC, executable=True)
        for name in kit_paths():
            file = ROOT / name
            if file.resolve() != file or not file.is_file():
                raise ValueError(f"Missing or non-public kit asset: {name}")
            add(name, file.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=ROOT / "artifacts" / "Interview-Coach.html")
    parser.add_argument("--kit", action="store_true", help="Also bundle a clean practice workspace as a sibling ZIP.")
    args = parser.parse_args()
    output = args.output
    document = build_html()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document, encoding="utf-8")
    print(output)
    if args.kit:
        kit = output.with_name(output.stem + "-Kit.zip")
        build_kit(kit, document)
        print(kit)

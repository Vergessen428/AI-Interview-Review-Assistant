# 面试教练 · Interview Coach

从一场面试开始，找到一句值得改的回答，换个场景练一次。通用面试按岗位要求、原问、首答、追问和补答复盘。产品经理岗位可以额外使用六项能力诊断。录入时可覆盖自动识别的模式。

## 功能

- **面试工作台**：JD 提取、录音转写（Gemini）、文字导入、单场带原文证据的复盘与行动项。
- **简历库**：维护多个简历版本；可上传 PDF / PNG / JPG / WebP 并解析成可编辑文本。
- **面经资料库**：Google Search 发现候选公开资料；录入原帖正文后由 AI 分为
  `AI 预审通过 · 待确认` / `待人工确认` / `不使用`。AI 结果只生成出题线索，复盘事实引用只允许人工确认后的资料，并保留原链接与日期。
- **PM 技能包**：产品判断、项目主导力、指标与实验、推进与协作、结构化表达、业务与岗位理解。
- **长短期记忆**：单场复盘保留当前上下文；阶段报告从历次已复盘面试中提取重复薄弱点、
  行动项和能力变化。
- **面后结果反馈**：可在面试档案中回填“等待结果 / 通过 / 未通过”，仅作为自报训练信号进入长期记忆，
  不改变本场评分，也不用于推断录用概率；样本不足时会明确降级。

数据默认保存在本机 `data/`（`interviews.json` / `resumes.json` / `research.json`），已被 Git 忽略。

## 目录结构

```text
app/
  web_app.py          # HTTP 服务与路由
  core/
    model_provider.py # 从环境变量装配模型客户端（唯一的 provider 装配点）
    models.py         # OpenAI 兼容 / Gemini / 多模型兜底，统一 complete(prompt) 接口
    multipart.py      # 标准库 multipart 解析（替代已弃用的 cgi）
    coaching_mode.py     # 选择通用面试或产品经理专项
    interview_review.py
    research_grounding.py
    audio_transcription.py
    interview_store.py
    practice_cases.py   # 练习档案身份和岗位归属
    practice_replay.py  # 核对合成原稿、历史复盘和逐题引文
    round_changes.py    # 首答、追问、补答之间的跨场对照
    resume_store.py
    research_store.py
    growth_memory.py
    pm_skills.py
  web/                # 前端（原生 HTML/CSS/JS，无构建步骤）
  data/               # 本地 JSON 数据（gitignore）
tests/                # 单元测试
static_demo/          # 演示资产和工作台共用的原话对照组件，部署时保留
docs/                 # 项目文档与界面截图（与运行无关）
```

## 本地运行

需要 Python 3.12+（仅标准库，无第三方依赖）。

```bash
test -f app/.env || cp app/.env.example app/.env   # 按需填入自己的模型密钥
python3 -B app/web_app.py
```

浏览器打开 http://127.0.0.1:8765 。服务只监听本机，`Ctrl-C` 停止。

本地回环地址不设访问口令时直接进入工作台；设置 `APP_ACCESS_TOKEN` 后需在登录框输入相同口令。
绑定到 `0.0.0.0` 或其他非回环地址时，非 Demo 模式必须设置 `APP_ACCESS_TOKEN`，否则服务会拒绝启动。

### 查看和练习

本机服务的[跨岗位演示](http://127.0.0.1:8765/demo/)使用合成档案。想保存试答、查看各场原话，另开终端运行以下命令。

```bash
APP_PRACTICE_WORKSPACE=1 python3 -B app/web_app.py --host 127.0.0.1 --port 8767
```

个人资料默认保存在 `app/data/`，独立练习保存在其 `practice/` 子目录。可以设置 `APP_DATA_DIR` 更改根目录。新建练习目录首次载入七场（两场通用面试与五场产品经理专项），重复启动不会覆盖试答。无需密钥也能查看原话、重练和保存。模型状态「已配置」只表示检测到配置。

如果打开 `APP_DEMO_MODE=1`，根路径转到静态回放，API 只读取单独的 `public-demo/` 目录，访客可以公开读取该目录。此设置优先于独立练习。不要向公开模式写入个人资料。

### 多模型兜底

文本复盘、JD 提取、资料预审和阶段报告支持按顺序切换模型：

```text
Gemini -> OpenAI -> DeepSeek -> OpenRouter -> Custom OpenAI-compatible endpoint
```

在 `.env` 填入至少两个供应商的 Key，并按需修改 `MODEL_FALLBACK_ORDER`。未配置的供应商会
自动跳过。只有网络错误、超时、限流或 API 错误才会切换；模型正常返回的内容不会被覆盖。

联网资料发现与音频/文件解析走 Gemini 原生 API（Google Search / Files），文本备用模型无法
完全替代这两项。

## 部署

见仓库根的 [DEPLOY_RENDER.md](../DEPLOY_RENDER.md)。部署到公网时**务必设置 `APP_ACCESS_TOKEN`**。

## 测试

```bash
python3 -m pytest tests/ -q
```

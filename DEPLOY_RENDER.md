# 部署到 Render

分享合成练习可以直接托管 [static_demo/](static_demo/) 或发送单文件。以下说明适用于需要 HTTP 后端的部署。方案是否可用、休眠和存储规则以部署时的服务设置为准。

## 公开演示

仓库的 [render.yaml](render.yaml) 使用 `APP_DEMO_MODE=1`。根路径会打开 `/demo/`，访客在页面上重答、看证据、切换报告时间，刷新后清空输入。提交分支不会自动更新未绑定该分支的服务。

1. 创建 Blueprint，选择 `Vergessen428/AI-Interview-Review-Assistant` 和需要部署的分支。确认构建读取该分支的 `render.yaml`。
2. 按需在平台配置 `APP_ACCESS_TOKEN` 和 `GEMINI_API_KEY`，密钥只填入环境设置。静态回放本身不需要模型。非演示模式对外监听需要口令。
3. 部署后先访问 `/healthz`，再从根路径查看三轮回放和五场档案。若要检查后端工作台，可打开 `/index.html`。
4. 公开模式使用 `APP_DATA_DIR/public-demo/`，首次创建示例档案时装入五场。重启不会覆盖已有目录。若磁盘临时分配，实例替换后无法保证保留修改。

**开启公开模式后，访客可读示例 API。** 管理口令只限制写入，禁止写入私人转写、简历、备份等敏感材料。升级时原根目录中的档案仍然保留，公开模式不会自动迁移这些资料。

## 个人工作台与持久化

个人使用时关闭公开演示模式，设置独立的访问口令并配置可写持久盘。例如可以这样调整 `render.yaml`。

```yaml
services:
  - type: web
    name: autumn-pm-coach
    runtime: python
    plan: starter                       # 付费，支持持久盘
    buildCommand: "true"
    startCommand: "python3 -B app/web_app.py --host 0.0.0.0 --port $PORT"
    healthCheckPath: /healthz
    disk:
      name: autumn-pm-data
      mountPath: /var/data
      sizeGB: 1
    envVars:
      - key: APP_DATA_DIR
        value: /var/data                # 数据存到持久盘
      - key: APP_ACCESS_TOKEN           # 不开 demo，档案 API 需口令
        sync: false
      - key: GEMINI_API_KEY
        sync: false
      - key: GEMINI_MODEL
        value: gemini-3.1-flash-lite
      - key: MODEL_FALLBACK_ORDER
        value: gemini,openai,deepseek,openrouter,custom
```

个人工作台的档案 API 受口令保护。`/demo/` 保持公开，只提供仓库自带的静态合成材料。

> 提示：自己日常用其实直接本地 `python3 -B app/web_app.py` 最省事，数据就在本机
> `app/data/`。使用在线服务前请先确认访问权限和数据保存位置。

---

## 可选：多模型兜底

服务建好后，可在 Render 环境变量里再加 `OPENAI_API_KEY`、`DEEPSEEK_API_KEY`、
`OPENROUTER_API_KEY` 或 `CUSTOM_MODEL_*`，Gemini 失败时自动切换。
见 `app/.env.example` 的模型名与地址。

## 说明

- `/healthz` 公开，返回恢复及运行状态；`/api/*` 的读写权限由 `APP_ACCESS_TOKEN` 和 `APP_DEMO_MODE`
  共同决定（详见 `docs/design/PROJECT_OVERVIEW.md` 安全模型一节）。
- 口令校验有 per-IP 限流：连续失败 5 次锁定 60 秒。
- `/api/*` 另有默认每来源 IP 每分钟 120 次的请求限流，可用 `APP_RATE_LIMIT_PER_MINUTE`
  调整；`/healthz` 不计入。该限流保存在单进程内，不能替代多实例网关、正式用户隔离或 WAF。
- 如果恢复回滚失败，`/healthz` 会返回 503，并要求先处理本地恢复标记；Render 仍只适合
  受口令保护的个人单实例实验，不应承载未隔离的多用户数据。

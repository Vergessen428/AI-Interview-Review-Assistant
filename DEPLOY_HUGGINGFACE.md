# 展示秋招助手

演示文件可以在本机直接打开。需要托管时，静态版和带后端的工作台分开部署。账号权限、资源和费用以创建服务时显示的信息为准。

## 发布静态回放

1. 在仓库根目录运行 `python3 -B scripts/static_demo_http_smoke.py`，检查静态资源和公开模式。只需要一个离线文件时运行 `python3 -B scripts/bundle_static_demo.py`，直接打开 `artifacts/Autumn-PM-Coach.html`。
2. 在 [Hugging Face Spaces](https://huggingface.co/new-space) 选择 Static。只分享合成材料时，可根据需要设置可见性。
3. 把 [static_demo/](static_demo/) **目录中的文件**上传至 Space 根目录，保留同层路径。包括入口 HTML、全部 JS、CSS、两份 SVG 和带 `sdk: static` 的 [README](static_demo/README.md)。不要把仓库、个人数据、密钥或本地配置一起上传。
4. 在发布后的 App 打开任意完整问答。选「再看报名率」并核对一个答案，切换成长报告截止时间，检查二面「指标与实验」的第 6 行原文。直接访问或刷新带 `#growth/2` 的地址，应保留截止时间。

静态版展示合成案例、历史模型评语和本地试答，不会保存访客数据或发起在线复盘。发布新版本时需同步更新完整目录，GitHub 开发分支本身不会替换这个站点。

## 运行带后端的工作台

需要录入、持久保存或新生成复盘时，使用仓库根目录的 [Dockerfile](Dockerfile)。示例镜像使用 Python 3.12，监听 7860。Docker Space 单独使用带 `sdk: docker` 的 README。不要把本机 `app/.env`、档案或备份上传到仓库。

- 个人工作台应关闭 `APP_DEMO_MODE`，在部署环境设置 `APP_ACCESS_TOKEN`。使用实时生成功能时，通过 Secrets 提供模型密钥，例如 `GEMINI_API_KEY`。将 `APP_DATA_DIR` 指向可写的持久目录，并确认备份策略。
- 如果开启 `APP_DEMO_MODE=1`，访客可公开读取 `public-demo/` 的示例档案，根路径直接打开静态回放。即使配置了写入口令，这个目录也只应存放公开合成数据。
- 想展示而不处理访客输入时，用上面的静态目录即可。

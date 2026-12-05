# 开发与文档维护

## 源码与测试

仓库为 uv 工作区，核心位于 `packages/core/`，包含 `src/`、`tests/` 和 `pyproject.toml`。`examples/` 生成演示资源，`site/` 构建展示网站。

在仓库根目录准备核心开发环境：

```sh
uv sync --all-packages
uv run --package analysis-video pytest packages/core/tests
```

工作区默认开发组提供 pytest、PyYAML；核心包依赖已在 `packages/core/pyproject.toml` 声明；测试使用合成视频和字幕，不下载语音模型。只改文档时，已有可用环境可直接运行测试，无需反复同步。

Web 报告的 HTML 与 JavaScript 位于核心包 `templates/`，导出时内嵌为单文件。标记与评估逻辑用 Node.js 20+ 的内置测试运行器验证，无 npm 项目依赖：

~~~sh
node --test packages/core/tests/web/*.test.cjs
~~~

交互修改另用浏览器检查桌面和窄屏、深浅色、标记保存及导入导出。发布检查见[发布流程](RELEASING.md)。

## 文档职责

- 根 README：项目能力、快速开始、结果入口。
- `docs/INSTALLATION.md`：安装方式、环境、可选依赖、Skill 注册及更新。
- `packages/core/src/analysis_video/guides/`：随包发布的中文运行参考。
- 包 README：各包职责与文档入口，不复制完整手册。
- `docs/RELEASING.md`：构建、校验、发行；CHANGELOG 在发布时维护。
- `site/`：中文展示页面，参数与配置链接到文档。

修改运行说明时只编辑对应主题 Markdown。`agent_guide.py` 负责加载主题并填入代码常量，默认输出完整指南；`agent-guide --topic` 用于按需阅读。字幕读取规则只维护在 `subtitles.md`。

Skill 源模板在 `skill.py`，仓库不保存生成副本。模板只保留发现入口、流程与约束，环境维护放在生成的 `references/maintenance.md`；修改后在临时目录生成检查，不覆盖使用者已安装的 Skill。

`test_agent_guide.py` 对照 CLI 检查命令、选项与默认值，`test_install_skill.py` 检查生成和更新行为。新增参考资源须确认进入 wheel 和 sdist；不要依赖仓库外部目录。构建方式见[发布流程](RELEASING.md)。

## 展示网站

```sh
python site/build.py --out _site --origin http://localhost:8000 --base ""
python -m http.server 8000 --directory _site
```

构建会重建指定输出目录，使用专门的预览目录。正文只维护 `site/body.zh.html`，样式在 `style.css`，模板在 `template.html`；旧 `/zh/` 路径保留跳转。

生产域名和 Cloudflare 路由由 `site/build.py`、`wrangler.toml` 及部署工作流管理，发布网站前应核对实际账号与目标域名。本地文档构建不执行部署。

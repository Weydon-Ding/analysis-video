# 发布流程

日常安装使用 Git 来源，不要求发布 PyPI。这里只维护 `analysis-video`（`packages/core`），发布标签为 `core-v<版本>`。HTML 模板与脚本随核心包分发，没有单独的 GUI 包。

## 发布前检查

在仓库根目录执行：

~~~sh
uv sync --locked --package analysis-video --group dev
uv run --locked --package analysis-video pytest packages/core/tests
node --test packages/core/tests/web/*.test.cjs
~~~

检查 HTML 在桌面和窄屏下的浏览、曲线、标记保存与导入导出；确认离线打开不请求外部脚本。检测算法变化时，用 `docs/media/demo-pipeline.mp4` 重跑并核对 README 的示例结果。

仅在正式准备发布时更新 `packages/core/pyproject.toml` 的版本和 CHANGELOG 对应章节。工作流会核对标签、版本及发布说明。当前版本已上传后不能覆盖相同的 PyPI 文件。

## 构建与校验

使用只存放本次构建的目录，避免旧版本混入：

~~~sh
uv build --package analysis-video --out-dir dist-release
uvx twine check --strict dist-release/*
~~~

检查 wheel 与 sdist：

- METADATA 包含 MIT 许可证、LICENSE 文件与 Markdown README。
- 包含 `analysis_video/templates/analysis-report.html` 和 `report-review.js`，以及 `guides/` 运行参考。
- 不含 Qt、语音识别后端或相关依赖。

在仓库外安装本次 wheel，执行 `--version`、`agent-guide`、`doctor`，避免本地源码掩盖打包遗漏。`doctor` 应返回退出码 0；可选 matplotlib 缺失不阻塞普通解析和 HTML。

`install-smoke.yml` 在独立目录验证基础安装和 `[viz]`，覆盖 Python 3.11–3.14 与支持平台，仅接受依赖 wheel。Windows ARM64 缺少必需的 OpenCV wheel，暂不属于支持范围。

## 自动发布

可先手动运行 `release.yml` 验证测试、安装矩阵和构建；手动运行不上传。确认后推送与版本一致的 `core-v<版本>` 标签，工作流验证通过后上传 PyPI 并创建 GitHub Release。

PyPI 使用 Trusted Publishing，配置须对应实际仓库、`release.yml` 与 `pypi` 环境。构建产物通过保留一天的 artifact 在任务间传递，GitHub Release 提供长期下载。

若改用手动上传，在全部检查通过后执行：

~~~sh
uvx twine upload dist-release/*
~~~

上传前确认目录只包含目标包和目标版本，不将其他构建混入。

## 发布后确认

在仓库外检查新版本的安装与入口：

~~~sh
uvx analysis-video@latest --version
uvx analysis-video@latest agent-guide
uvx analysis-video@latest doctor
~~~

核对 PyPI 的 README、许可证与链接，下载发行包验证模板、脚本和运行参考完整。日常项目仍沿用原安装来源与锁文件，不因发行检查改变用户环境。

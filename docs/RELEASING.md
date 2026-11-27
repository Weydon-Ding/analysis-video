# 发布流程

当前安装方式使用 Git 仓库，日常修改不要求发布新的 PyPI 包，安装命令见 [中文 README](../README.zh.md)。本文保留维护发行包时需要的检查和发布步骤；仅阅读或修改本文不会执行发布。

已上传到 PyPI 的同版本文件不能原地覆盖，上传应放在全部检查之后。以下命令使用 Bash 语法，在 Windows 上使用 Bash 环境执行，不要直接粘贴到 PowerShell。

两个发行包的版本彼此独立：

| 包 | 目录 | 标签 | 版本定义 |
|---|---|---|---|
| `analysis-video`（核心 CLI） | `packages/core` | `core-v<版本>` | `packages/core/pyproject.toml` |
| `analysis-video-gui`（调试 GUI） | `packages/gui` | `gui-v<版本>` | `packages/gui/pyproject.toml` |

保留在同一个仓库，是因为 GUI 依赖核心的 `metadata.json`、`state.json` 等产物结构，格式变化和 GUI 适配应能在同一次提交中完成，GUI 测试也会运行真实的核心流水线。

**先发布核心，再发布依赖它的 GUI。** 当前 GUI 声明 `analysis-video>=0.1.1,<0.2`；实际范围以 `packages/gui/pyproject.toml` 为准。若索引中没有符合范围的核心，GUI 安装会失败。`release.yml` 会验证该范围能否实际解析，不只是检查包名是否存在。同日发布两个包见[核心 → GUI 连续发布](#核心--gui-连续发布)。

以下 1～6 步面向单个包。`$PKG` 表示 `analysis-video` 或 `analysis-video-gui`，`$DIR` 表示 `packages/core` 或 `packages/gui`。

## 1. 发布前检查

```bash
uv sync
uv run pytest "$DIR/tests"          # 要求没有失败，不固定测试数量
```

指定测试目录是因为直接运行 `uv run pytest` 会按根配置测试两个包。GUI 的 `analyzed` fixture 运行真实流水线，对无字幕视频调用 Whisper，并从 HuggingFace 下载显式指定的 tiny 权重，约 71MB，需要网络。只发布核心时无需承担该成本。发布 GUI 时需要验证这条路径，Linux 还需与 release.yml 一致的 Qt 和音频运行库。

**发布核心时检查演示产物。** README 记录了演示视频的实际结果：5 个画面、6 张图片、0 个候选被拒绝；两张配图也来自同次运行。检测阈值变化后不能让这些数字与实际行为脱节。

```bash
uv run analysis-video analyze docs/media/demo-pipeline.mp4 --out "$(mktemp -d)/demo" \
  | python3 -c 'import json,sys; r=json.load(sys.stdin)["stages"][2]["runs"][0]; \
      print(r["n_screens"], r["n_frames"], r["n_rejected"])'
# 预期输出：5 6 0
```

结果不同应查明原因，并按 [examples/README.md](../examples/README.md) 重新生成演示资源，而非只改 README 的数字。演示视频针对默认检测阈值留有余量，结果变化可能说明阈值已越过这一余量，不应到发布前才首次评估。

**在工作区外检查安装。** 工作区内的 uv.lock 固定了开发依赖组合，可能掩盖最终用户遇到的解析失败。

```bash
TMP=$(mktemp -d) && cp -R "$DIR" "$TMP/pkg" && cd "$TMP"
test ! -e "$TMP/pyproject.toml"     # 不应把工作区根配置一起复制过来

# 仅检查 GUI 时：所需核心可能尚未发布，先构建并作为本地候选提供。
# 与 install-smoke.yml 的方式一致。
[ "$DIR" = packages/gui ] && \
  (cd "$OLDPWD" && uv build --package analysis-video --out-dir "$TMP/idx") && \
  FIND="--find-links $TMP/idx" || FIND=""

uv pip install --dry-run --python 3.12 --target "$TMP/t" --no-build $FIND ./pkg
```

`--no-build` 要求依赖通过 wheel 解析，避免回退到在用户环境中容易失败的源码编译。平台矩阵也需要检查：

```bash
# 核心
PLATS="aarch64-apple-darwin x86_64-apple-darwin
       x86_64-manylinux_2_28 aarch64-manylinux_2_28 x86_64-pc-windows-msvc"
# GUI：aarch64 的 Qt wheel 需要 glibc 2.31，下限高于核心。
PLATS="aarch64-apple-darwin x86_64-apple-darwin
       x86_64-manylinux_2_28 aarch64-manylinux_2_31 x86_64-pc-windows-msvc"

# 选择与目标包对应的 PLATS 和 SPECS；不要依次赋值后误用最后一组。
SPECS=(./pkg './pkg[stt]')          # 核心：基础安装和可选 STT 都检查
SPECS=(./pkg)                       # GUI：检查基础安装

for SPEC in "${SPECS[@]}"; do
  for PLAT in $PLATS; do
    for PY in 3.11 3.12 3.13 3.14; do
      uv pip install --dry-run --python "$PY" --python-platform "$PLAT" \
         --target "$TMP/t" --no-build $FIND "$SPEC" >/dev/null 2>&1 \
        && echo "ok   $SPEC $PLAT py$PY" || echo "FAIL $SPEC $PLAT py$PY"
    done
  done
done
```

预期列表中的适用组合全部成功。已知不支持的组合包括 Windows ARM64（核心必需的 opencv-python-headless 无可用 wheel，与是否安装 [stt] 无关），以及 GUI 的 Linux aarch64 glibc 低于 2.31。

STT 平台条件以核心 pyproject.toml 为准：0.1.1 已支持 macOS 14 及以上的 Apple Silicon + Python 3.14 MLX；macOS Intel + Python 3.14 仍不安装 STT 后端。可选后端缺失时，预期是基础安装成功、doctor 报告该能力不可用。其他应支持组合若失败，停止发布。

还要确认**基础安装没有引入 STT 后端**。即使意外引入，解析也可能成功，因此不能只看上面的循环。install-smoke.yml 的 resolve 任务会检查 mlx-whisper 和 faster-whisper；人工检查时查看 uv 写到 stderr 的 dry-run 结果。

在工作区外检查 GUI 时，`packages/gui/pyproject.toml` 不应包含 `[tool.uv.sources]`。该声明属于根配置，否则 uv 会报 `references a workspace ... but is not a workspace member`。

## 2. 构建

在仓库根目录执行：

```bash
rm -rf dist-release
uv build --package "$PKG" --out-dir dist-release
```

- 必须指定 `--package`。根配置没有 [project]，直接 uv build 不会构建成员包；--all-packages 会混入两个包的产物。
- 使用独立的 dist-release，每次先确认目录位置再清理，避免旧构建混入，连续发布两个包时尤其如此。
- 上传前检查并明确目标文件。下文的通配符仅适用于已清空、只含本次目标包产物的目录。

## 3. 检查发行文件

```bash
uvx twine check --strict dist-release/*
```

使用 --strict 将警告也纳入发布检查。检查以下元数据，缺少任何一项都不上传：

```bash
unzip -p dist-release/*.whl '*/METADATA' | \
  grep -E "^(License-Expression|License-File|Description-Content-Type)"
# License-Expression: MIT
# License-File: LICENSE
# Description-Content-Type: text/markdown
unzip -l dist-release/*.whl | grep licenses/LICENSE    # 确认许可证正文已打包
```

GUI 还需检查核心依赖：

```bash
unzip -p dist-release/*.whl '*/METADATA' | grep '^Requires-Dist: analysis-video'
# 范围应与 packages/gui/pyproject.toml 一致，当前为 >=0.1.1,<0.2。
```

## 4. TestPyPI 演练

正式上传前，用同一组文件演练：

```bash
uvx twine upload --repository testpypi dist-release/*
```

在 <https://test.pypi.org/manage/account/token/> 创建测试站点令牌，通过本机的 ~/.pypirc 或 TWINE_USERNAME、TWINE_PASSWORD 配置；不要将令牌写入仓库或聊天记录。

上传后检查页面的 README、许可证和链接，并在工作区外安装。TestPyPI 通常不含完整依赖，需从正式 PyPI 补充：

```bash
uvx --index-url https://test.pypi.org/simple/ \
    --extra-index-url https://pypi.org/simple/ \
    analysis-video agent-guide | head -5
```

--version 只能确认可安装和启动；agent-guide 在导入时从模块常量组装，能暴露包内源码模块遗漏。

同时检查 doctor。基础安装应返回退出码 0、ok: true，并将 speech-recognition 报告为 available: false，因为 STT 属于可选依赖。缺少能力不是环境损坏。若 ok: false 或退出码 4，则需检查是否漏了必需模块。

```bash
uvx --index-url https://test.pypi.org/simple/ \
    --extra-index-url https://pypi.org/simple/ \
    analysis-video doctor
uvx --index-url https://test.pypi.org/simple/ \
    --extra-index-url https://pypi.org/simple/ \
    'analysis-video[stt]' doctor
# 支持的环境应显示语音识别能力可用；历史实测完整安装下载约 326MB。
```

这些是发行测试命令。日常使用应继续采用 README 中指定的 Git 来源；核对测试输出中的版本和来源，避免实际运行的是另一索引或缓存中的包。

## 5. 正式上传

确认 dist-release 只包含当前包、当前版本的目标文件后：

```bash
uvx twine upload dist-release/*
```

## 6. 发布后确认

```bash
cd /tmp && uvx analysis-video@latest --version
cd /tmp && uvx analysis-video@latest agent-guide | head -5
cd /tmp && uvx analysis-video@latest doctor
cd /tmp && uvx 'analysis-video[stt]@latest' doctor
cd /tmp && uvx analysis-video-gui@latest --help    # 发布了 GUI 时执行
```

使用 @latest 是为了检查新版本，避免仅传包名时复用缓存中的旧版本。

- 在对应 PyPI 项目页面检查 README、许可证及链接。
- 检查 [CHANGELOG.md](../CHANGELOG.md) 对应包和版本的章节。
- 若通过标签发布，检查 GitHub Release 是否包含 .whl、.tar.gz 及该版本的更新说明。

**手动上传和标签自动发布只选一条路径。** 手工上传后再推标签，release.yml 会尝试重复上传；gh-action-pypi-publish 默认不跳过已有文件，可能报 400（File already exists）。不要为补一个标签而重复执行上传流程。若只需记录已手动发布的版本，应先明确该标签是否会触发工作流及其后续影响。

## 核心 → GUI 连续发布

两个包同日发布时，先核心、后 GUI，中间检查索引传播。PyPI 项目页显示新版本，不代表依赖解析立即能取得该版本，因此不要同时推送两个标签。

发布前应完成：

- 仓库已经公开。核心 README 中用于 PyPI 展示的图片是 raw.githubusercontent.com 绝对地址；私有仓库会使图片 404。先公开仓库，再发布。
- 为核心登记 pending publisher，见[首次公开发布前登记](#首次公开发布前登记)。否则 publish 任务会因认证失败而停止。
- 首次发布时，GUI 的 pending publisher 不能与核心以相同的所有者、仓库、工作流、环境组合同时登记；在核心发布后再登记 GUI。
- 将两个包版本标题中的“未发布”替换为实际日期。changelog_section.py 对未发布标记只警告，不阻断；缺少章节与缺少日期不是同一种错误。
- 重新生成根 SKILL.md，确认 CI 的 changelog、skill-sync 检查通过。

0. **先运行 dry_run。** 使用相同 verify 任务但不上传；publish 只在标签推送时运行。

   ```bash
   gh workflow run release.yml -f package=core -f dry_run=true
   # GUI 也单独运行一次，将 package 改为 gui。
   ```

   本地通过不代表 CI 通过。0.1.0 曾因 macOS Bash 3.2 与 runner Bash 5 的行为差异，以及 runner 的 bash -e 语义，在本应通过的组合上失败。先 dry-run，可避免推标签后再修改标签，甚至上传已发生而无法原地覆盖。

1. **推核心标签。** 当两个包的版本声明已同时准备好时，两标签可指向同一提交；期间不要随意修改版本声明，否则标签、pyproject 和 CHANGELOG 会不一致。

   ```bash
   git tag core-v0.1.1 && git push origin core-v0.1.1
   ```

   版本号仅为格式示例，实际发布使用尚未发布的目标版本，不重复创建已有标签。

2. **等待核心 release 工作流成功。** publish 失败时不要继续推 GUI 标签，否则可能留下依赖不存在核心版本的 GUI。

3. **检查索引传播。** 在工作区外忽略旧缓存，范围必须与 GUI pyproject 声明一致：

   ```bash
   cd /tmp && uv pip install --dry-run --refresh --no-deps --no-build \
     --python 3.12 --target /tmp/coregate 'analysis-video>=0.1.1,<0.2'
   # 输出应出现满足范围的目标核心版本；uv 将解析清单写入 stderr。
   ```

   **3.5，仅首次发布：此时登记 GUI pending publisher。** 在 <https://pypi.org/manage/account/publishing/> 填写 analysis-video-gui，其余四项与核心相同。核心成功发布后才会从 pending 列表移出，释放该组合；已发布过的 GUI 从项目设置管理，无需重复。

4. **推 GUI 标签。**

   ```bash
   git tag gui-v0.1.1 && git push origin gui-v0.1.1
   ```

   release.yml 的“验证 GUI 所需核心可从索引解析”步骤按 30 秒间隔最多尝试 10 次。仍失败则停止，不上传任何 GUI 文件；发布顺序由这个实际检查约束。

5. **分别执行发布后检查。** GUI 安装会从索引取得核心，因此 GUI --help 成功也验证了两个包的依赖可以组合。

若核心主次版本超出 GUI 的 <0.2 上限，需更新 GUI 依赖范围；此时先发布新核心，再在更新 GUI 约束的提交上创建 gui-v* 标签，索引检查也应使用新范围。

## 升级版本

两个包独立升版；只改 GUI 就只升 GUI。analysis_video.__version__ 读取安装元数据，无需另改。

1. 更新目标包 pyproject.toml 的 version。
2. 在 CHANGELOG 对应包章节顶部新增 `## [<版本>] — <日期>`，或将已积累条目的 [Unreleased] 标题改为实际版本。release.yml 通过 changelog_section.py 提取该节，找不到会在上传前停止。
3. 核心升级后重新生成根 SKILL.md。该文件包含生成时版本，CI 会对照模板生成结果。

   ```bash
   uv run --package analysis-video analysis-video install-skill --dir "$(mktemp -d)"
   # 将输出 JSON 的 path 指向的文件复制为仓库根 SKILL.md。
   ```

   同步供其他仓库使用的生成副本；中文译本需单独维护。
4. 执行 uv lock 更新工作区锁文件。
5. 执行上述检查与所选择的发布路径。
6. 使用 core-v<版本> 或 gui-v<版本> 标签。

## 自动化

同一个 .github/workflows/release.yml 接收 core-v* 与 gui-v*，根据前缀选择包，避免复制两套元数据检查后产生漂移。workflow_dispatch 可选择包并仅运行 dry_run。

标签流程依次为：**验证 → 上传 PyPI → 创建 GitHub Release**。github-release 任务上传 .whl、.tar.gz，并将该版本 CHANGELOG 作为正文；标题使用“发行包名称 + 版本”，例如 analysis-video 0.1.1。只有核心设置 Latest 标记。Actions 的构建附件有保留期限，原配置为 90 天，且下载条件不同，不能替代 Release 中的长期发行文件。

### 首次公开发布前登记

工作流使用 PyPI Trusted Publishing（OIDC，无需长期发布令牌）。两个项目分别登记，未发布名称和已有项目的入口不同：

- 尚未发布：账户的 pending publisher 页面，<https://pypi.org/manage/account/publishing/>。
- 已发布：项目设置，`pypi.org/manage/project/<包名>/settings/publishing/`。项目不存在时没有此页面。

两者填写的字段相同：仓库所有者、仓库名称、工作流文件 release.yml、环境名称 pypi。应填写实际准备发布的仓库信息，不照抄其他人的所有者。

需要理解三点：

- Pending publisher 不预留包名，其他人仍可能先发布同名项目。
- 首次上传成功后，pending 登记自动转成项目的普通 trusted publisher，之后由项目设置管理。
- Pending 登记要求“所有者、仓库、工作流、环境”组合唯一。本工作流两包使用相同组合，同时登记第二个会收到配置已被另一项目名称登记的错误。0.1.0 首次发布曾遇到此问题。

按顺序处理：

```text
① 将 analysis-video 登记为 pending publisher
② 推 core-v* 标签，发布核心
   └ 核心转为普通 publisher，从 pending 列表移出
③ 将 analysis-video-gui 登记为 pending publisher
   └ 这一步需要人工登记，必须在②成功之后
④ 推 gui-v* 标签，发布 GUI
```

增加第三个包时，同一组合仍有此限制。可继续依次发布，也可提前将发布任务和环境拆成 pypi、pypi-gui 等不同组合；后者涉及真实上传路径，应在发布日前单独修改并验证。

publish 任务使用名为 pypi 的 GitHub environment。首次引用时可自动创建；名称必须与 PyPI 登记完全一致，否则认证失败。若需要人工审批，可在仓库 Settings → Environments → pypi 配置保护规则。

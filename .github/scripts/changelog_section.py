#!/usr/bin/env python3
"""从 CHANGELOG.md 提取指定包、指定版本的章节并输出到 stdout。

同一文件使用 H1 区分包、H2 区分版本；两个包的版本彼此独立。release.yml 在上传前的 verify 阶段检查章节是否存在，上传后的 github-release 阶段用它生成发布说明。共用此脚本，避免两处规则漂移。警告以 `::warning::` 前缀写入 stderr，供 GitHub Actions 展示。

用法：changelog_section.py <发行包名称> <版本> [--changelog 路径]
示例：changelog_section.py analysis-video 0.1.0
退出码：0 表示找到并输出正文；1 表示未找到，原因写入 stderr。"""
import argparse
import re
import sys
from pathlib import Path

# 仓库根目录的 CHANGELOG.md；本脚本位于 .github/scripts/。
DEFAULT_CHANGELOG = Path(__file__).resolve().parents[2] / "CHANGELOG.md"


def find_section(text: str, dist: str, version: str) -> tuple[str, str]:
    """返回（标题行、正文）；不存在时抛出 SystemExit(1)。先按 H1（包名）限定范围，再查找 H2（版本）。包名后必须有边界，避免把 analysis-video-gui 误认为 analysis-video。"""
    lines = text.splitlines()
    name = re.escape(dist)
    h1 = re.compile(rf"^#\s+{name}(?![\w-])")
    any_h1 = re.compile(r"^#\s+\S")
    h2 = re.compile(rf"^##\s+\[{re.escape(version)}\]")
    any_h2 = re.compile(r"^##\s+\S")

    start = next((i for i, ln in enumerate(lines) if h1.match(ln)), None)
    if start is None:
        sys.exit(f"CHANGELOG 中没有 '# {dist} …' 章节")
    end = next((i for i in range(start + 1, len(lines)) if any_h1.match(lines[i])),
               len(lines))

    body_start = next((i for i in range(start + 1, end) if h2.match(lines[i])), None)
    if body_start is None:
        sys.exit(f"CHANGELOG 的 '{dist}' 章节中没有 '## [{version}]' — "
                 f"请确认已将 [Unreleased] 确定为 [{version}]")
    body_end = next((i for i in range(body_start + 1, end) if any_h2.match(lines[i])),
                    end)
    body = lines[body_start + 1:body_end]
    # 包之间的水平分隔线（---）不属于前一章节的正文；它不是 H1/H2，需要在此单独剔除。
    rule = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
    while body and (not body[-1].strip() or rule.match(body[-1])):
        body.pop()
    return lines[body_start], "\n".join(body).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dist", help="发行包名称（analysis-video 或 analysis-video-gui）")
    ap.add_argument("version", help="版本（例如：0.1.0）")
    ap.add_argument("--changelog", type=Path, default=DEFAULT_CHANGELOG)
    args = ap.parse_args()

    if not args.changelog.exists():
        sys.exit(f"{args.changelog} 不存在")

    heading, body = find_section(args.changelog.read_text(encoding="utf-8"),
                                 args.dist, args.version)
    # 若待发布版本仍写着“未发布”，说明文档尚未更新。仅警告，不阻止上传。
    # 历史 CHANGELOG 仍可能使用旧韩文标签，保留识别能力。
    if any(label in heading for label in ("未发布", "\ubbf8\ubc1c\ud589")):
        print(f"::warning::CHANGELOG 中的 '{heading.strip()}' 仍标记为未发布 "
              f"— 请改为发布日期", file=sys.stderr)
    if not body:
        sys.exit(f"CHANGELOG 的 '{args.dist}' / '{args.version}' 章节为空")
    print(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

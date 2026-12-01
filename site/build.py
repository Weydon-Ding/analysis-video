"""构建中文展示页与旧路径跳转；仅用标准库，FAQ 从正文提取。"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tomllib
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent

ORIGIN = "https://lab.hwanyong.com"
BASE = "/analysis-video"

# Cloudflare 统计的公开站点标识，随页面发送，不是秘密；此路径归属同一主机站点统计。
CF_BEACON_TOKEN = "d10ef3756f0a47f48b7896721f153bfa"

# 统计脚本 URL 会更新，不能固定 integrity 哈希，否则上游更新后统计会静默停止。
CF_BEACON = (
    '<script type="module" src="https://static.cloudflareinsights.com/beacon.min.js"'
    f" data-cf-beacon='{{\"token\": \"{CF_BEACON_TOKEN}\"}}'></script>"
)

REPO = tomllib.loads((ROOT / "packages/core/pyproject.toml").read_text("utf-8"))["project"]["urls"]["Repository"]
INSTALL = f"{REPO}/blob/main/docs/INSTALLATION.md"

# 正文图片以 docs 为唯一来源，构建时复制，避免 README 与网页各维护一份。
MEDIA = ("context-example.png", "gui-timeline.png", "gui-workbench.png", "og-card.png",
         "loop-en.svg", "loop-zh.svg", "pipeline-en.svg", "pipeline-zh.svg")

STRINGS = {
    "zh": {
        "path": "",
        "og_locale": "zh_CN",
        "title": "analysis-video — 将视频变为 AI 可读的上下文",
        "description": (
            "将教学和录屏视频转为 LLM 可读的 Markdown，按画面对齐关键帧、时间与对白。"
            "支持字幕、本地识别和远程 ASR，自动生成 HTML 查看页。"
        ),
        "og_image_alt": (
            "analysis-video — 将视频变为 AI 可读的上下文。"
            "关键帧、时间与对白。"
        ),
        "nav_label": "项目链接",
        "footer_note": (
            "analysis-video 是开源命令行工具，只读取本地文件，"
            "显式启用远程 ASR 时会上传音频到指定服务。"
        ),
        "app_description": (
            "将教学、录屏与幻灯片视频转为 LLM 可读 Markdown 的命令行工具。"
            "包括按画面变化选取的关键帧、各画面持续时间，"
            "以及对齐的对白，另提供用户 HTML 查看页。可使用字幕、本地语音识别或远程 ASR。"
        ),
    },
}


class FaqParser(HTMLParser):
    """从 details/summary 提取问答纯文本，生成与可见页面一致的 FAQPage，丢弃 HTML 标签。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pairs: list[tuple[str, str]] = []
        self._depth = 0          # 是否位于 details 内。
        self._in_summary = False
        self._q: list[str] = []
        self._a: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "details":
            self._depth += 1
            self._q, self._a = [], []
        elif tag == "summary" and self._depth:
            self._in_summary = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "summary" and self._depth:
            self._in_summary = False
        elif tag == "details" and self._depth:
            self._depth -= 1
            q = " ".join("".join(self._q).split())
            a = " ".join("".join(self._a).split())
            if q and a:
                self.pairs.append((q, a))

    def handle_data(self, data: str) -> None:
        if not self._depth:
            return
        (self._q if self._in_summary else self._a).append(data)


def core_version() -> str:
    """读取包版本用于 softwareVersion，避免每次发布后网页版本过期。"""
    data = tomllib.loads((ROOT / "packages" / "core" / "pyproject.toml").read_text("utf-8"))
    return data["project"]["version"]


def jsonld(lang: str, canonical: str, origin: str, faq: list[tuple[str, str]],
           version: str) -> str:
    """将 SoftwareApplication 与 FAQPage 放入一个 @graph，统一描述文档。"""
    s = STRINGS[lang]
    graph: list[dict] = [
        {
            "@type": "SoftwareApplication",
            "@id": f"{canonical}#software",
            "name": "analysis-video",
            "url": canonical,
            "description": s["app_description"],
            "applicationCategory": "DeveloperApplication",
            "applicationSubCategory": "Command Line Tool",
            "operatingSystem": "macOS, Linux, Windows",
            "softwareVersion": version,
            "downloadUrl": INSTALL,
            "installUrl": INSTALL,
            "codeRepository": REPO,
            "programmingLanguage": "Python",
            "runtimePlatform": "Python 3.11–3.14",
            "license": "https://opensource.org/licenses/MIT",
            "isAccessibleForFree": True,
            "inLanguage": lang,
            "author": {"@type": "Person", "name": "hwanyong", "url": "https://github.com/hwanyong"},
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            "image": f"{origin}/media/og-card.png",
        }
    ]
    if faq:
        graph.append({
            "@type": "FAQPage",
            "@id": f"{canonical}#faq",
            "inLanguage": lang,
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": q,
                    "acceptedAnswer": {"@type": "Answer", "text": a},
                }
                for q, a in faq
            ],
        })
    payload = {"@context": "https://schema.org", "@graph": graph}
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return f'<script type="application/ld+json">\n{body}\n</script>'


def sitemap(urls: dict[str, str], lastmod: str) -> str:
    """站点地图每项列出所有语言（含自身）的 hreflang 替代 URL。"""
    alts = "".join(
        f'\n    <xhtml:link rel="alternate" hreflang="{code}" href="{href}"/>'
        for code, href in urls.items()
    )
    alts += f'\n    <xhtml:link rel="alternate" hreflang="x-default" href="{urls["zh"]}"/>'
    entries = "".join(
        f'\n  <url>\n    <loc>{href}</loc>\n    <lastmod>{lastmod}</lastmod>'
        f"\n    <changefreq>monthly</changefreq>"
        f"\n    <priority>{'1.0' if code == 'zh' else '0.9'}</priority>{alts}\n  </url>"
        for code, href in urls.items()
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"\n'
        '        xmlns:xhtml="http://www.w3.org/1999/xhtml">'
        f"{entries}\n</urlset>\n"
    )


def build(out: Path, base: str, origin: str) -> int:
    template = (SITE / "template.html").read_text("utf-8")
    style = (SITE / "style.css").read_text("utf-8")
    version = core_version()

    urls = {
        code: f"{origin}{base}/{s['path']}".rstrip("/") + "/"
        for code, s in STRINGS.items()
    }

    if out.exists():
        shutil.rmtree(out)

    # docs/media 为图片源，缺任一资源立即失败，避免发布带损坏分享图的页面。
    media_out = out / "media"
    media_out.mkdir(parents=True)
    for name in MEDIA:
        src = ROOT / "docs" / "media" / name
        if not src.is_file():
            print(
                f"错误：docs/media/{name} 不存在。"
                + ("请先运行 python site/make_og_card.py 生成。"
                   if name == "og-card.png" else ""),
                file=sys.stderr,
            )
            return 1
        shutil.copy2(src, media_out / name)

    newest = max(
        (SITE / f).stat().st_mtime
        for f in ("template.html", "style.css", "body.zh.html", "build.py")
    )
    lastmod = datetime.fromtimestamp(newest, timezone.utc).date().isoformat()

    for lang, s in STRINGS.items():
        body = (SITE / f"body.{lang}.html").read_text("utf-8")
        body = body.replace("{{repo}}", REPO).replace("{{install}}", INSTALL)
        parser = FaqParser()
        parser.feed(body)

        page = template
        for key, value in {
            "lang": lang,
            "title": s["title"],
            "description": s["description"],
            "og_image_alt": s["og_image_alt"],
            "og_locale": s["og_locale"],
            "nav_label": s["nav_label"],
            "footer_note": s["footer_note"],
            "canonical": urls[lang],
            "repo": REPO,
            "install": INSTALL,
            "origin": f"{origin}{base}".rstrip("/"),
            "base": base,
            "style": style,
            # 仅生产 origin 注入统计；本地预览及其他部署不发送统计，避免污染数据。
            "analytics": CF_BEACON if origin == ORIGIN else "",
            "jsonld": jsonld(lang, urls[lang], f"{origin}{base}".rstrip("/"),
                             parser.pairs, version),
            "body": body.replace("{{base}}", base),
        }.items():
            page = page.replace("{{" + key + "}}", value)

        if "{{" in page:
            leftover = page[page.index("{{"): page.index("{{") + 40]
            print(f"错误：仍有未替换占位符：{leftover!r}", file=sys.stderr)
            return 1

        dest = out / s["path"] / "index.html" if s["path"] else out / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(page, "utf-8")
        print(f"  {dest.relative_to(out)}  ({len(page):,} bytes, FAQ {len(parser.pairs)} 项)")

    legacy = out / "zh" / "index.html"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(
        '<!doctype html><html lang="zh"><meta charset="utf-8">'
        '<meta http-equiv="refresh" content="0;url=../">'
        '<title>文档已迁移</title><a href="../">打开中文文档</a></html>',
        encoding="utf-8",
    )

    # 不生成子路径 robots.txt，爬虫只读取域名根目录。站点地图通过 Search Console 或主站 robots 声明。
    (out / "sitemap.xml").write_text(sitemap(urls, lastmod), "utf-8")

    # 写 .nojekyll，防止 GitHub Pages 二次处理时忽略下划线目录。
    (out / ".nojekyll").write_text("", "utf-8")

    print(f"  sitemap.xml  (lastmod {lastmod})")
    print(f"→ {out}  [analysis-video {version}]")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=ROOT / "_site", help="输出目录")
    p.add_argument("--base", default=BASE,
                   help="网站路径前缀，本地预览可设为空。")
    p.add_argument("--origin", default=ORIGIN, help="规范 URL 的源站")
    a = p.parse_args()
    return build(a.out, a.base.rstrip("/"), a.origin.rstrip("/"))


if __name__ == "__main__":
    raise SystemExit(main())

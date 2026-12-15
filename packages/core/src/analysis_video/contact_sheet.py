"""将已有截图按时间排成带时间戳的阅读拼图。"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from PIL import Image, ImageDraw, ImageFont

from . import budget, cache

TS_RE = re.compile(r"_t(\d+(?:\.\d+)?)\.jpg$")
LABEL_H = 22
PAD = 6
DEFAULT_MAX_EDGE = 1568
DEFAULT_MIN_CELL_W = 280
BG = (18, 18, 18)
FG = (220, 220, 220)


@dataclass(frozen=True)
class Grid:
    cols: int
    rows: int
    cell_h: int
    width: int
    height: int

    @property
    def long_edge(self) -> int:
        return max(self.width, self.height)


def choose_grid(count: int, cell_w: int, cell_h: int, max_edge: int,
                cols: int | None = None) -> Grid:
    best_score = None
    for columns in range(1, count + 1) if cols is None else (min(cols, count),):
        rows = (count + columns - 1) // columns
        grid = Grid(columns, rows, cell_h,
                    columns * (cell_w + PAD) + PAD,
                    rows * (cell_h + LABEL_H + PAD) + PAD)
        score = (max(max_edge, grid.long_edge), columns * rows - count, grid.long_edge)
        if best_score is None or score < best_score:
            best, best_score = grid, score
    return best


def scaled_height(image: Image.Image, cell_w: int) -> int:
    return max(1, cell_w * image.height // image.width)


def plan_pages(frames: list[tuple[float, Path]], heights: dict[Path, int], cell_w: int,
               max_edge: int, min_cell_w: int, cols: int | None):
    pages = []
    start = 0
    while start < len(frames):
        cell_h = 0
        best = None
        for end in range(start, len(frames)):
            cell_h = max(cell_h, heights[frames[end][1]])
            grid = choose_grid(end - start + 1, cell_w, cell_h, max_edge, cols)
            if cell_w * max_edge < min_cell_w * grid.long_edge:
                break
            best = grid
        else:
            end = len(frames)
        if best is None:
            raise ValueError(f"{frames[start][1].name}: even one frame is below --min-cell-w; "
                             "increase --max-edge or lower --min-cell-w")
        pages.append((frames[start:end], best))
        start = end
    return pages



def frame_groups(directory: Path, per_scene: bool):
    originals = directory / "frames"
    cached = budget.read_directory(directory)
    legacy = directory / "read"
    for folder in (originals, legacy):
        if folder.resolve() != directory.resolve() / folder.name:
            raise ValueError(f"无效的截图目录：{folder}")
    manifest = directory / "frames.json"
    groups = defaultdict(list)
    if manifest.is_file():
        records = json.loads(manifest.read_bytes())["records"]
    elif per_scene:
        raise ValueError("按画面分组需要 frames.json")
    else:
        names = {path.name for folder in (originals, cached, legacy) for path in folder.glob("scene_*.jpg")}
        records = [{"image": name, "time": float(match[1])} for name in sorted(names)
                   if (match := TS_RE.search(name))]
    for record in records:
        if record.get("status") == "rejected":
            continue
        name = Path(record["image"]).name
        original = originals / name
        modified = original.stat().st_mtime_ns if original.is_file() else 0
        for source in (cached / name, legacy / name, original):
            if source.is_symlink() or not source.is_file() or source.stat().st_mtime_ns < modified:
                continue
            try:
                with Image.open(source) as image:
                    image.verify()
            except OSError:
                continue
            break
        else:
            raise ValueError(f"找不到可读截图：{name}")
        screen = int(record["screen"]) if per_scene else None
        groups[screen].append((float(record["time"]), source))
    if not groups:
        raise ValueError("没有可拼接的截图，请先运行 frames")
    for screen in sorted(groups):
        yield screen, sorted(groups[screen])


def draw_sheet(frames, grid, cell_w):
    sheet = Image.new("RGB", (grid.width, grid.height), BG)
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()

    for index, (time, path) in enumerate(frames):
        row, column = divmod(index, grid.cols)
        left = PAD + column * (cell_w + PAD)
        top = PAD + row * (grid.cell_h + LABEL_H + PAD)
        with Image.open(path) as image:
            resized = image.convert("RGB").resize((cell_w, scaled_height(image, cell_w)), Image.Resampling.LANCZOS)
        sheet.paste(resized, (left, top))
        draw.text((left + 4, top + grid.cell_h + 3), f"{time:.2f}s", fill=FG, font=font)

    return sheet


def generate(directory: Path, *, cell_w=380, min_cell_w=None, max_edge=DEFAULT_MAX_EDGE,
             cols=None, quality=88, per_scene=False, output=None):
    if min_cell_w is None:
        min_cell_w = min(DEFAULT_MIN_CELL_W, cell_w)
    if not 1 <= min_cell_w <= cell_w or max_edge < 1 or (cols is not None and cols < 1):
        raise ValueError("格宽、长边预算、列数必须为正，最小格宽不能大于格宽")
    if not 1 <= quality <= 100:
        raise ValueError("JPEG 质量应在 1 到 100 之间")
    if output and output.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        raise ValueError("导出格式应为 JPEG 或 PNG")
    folder = cache.directory(directory) / "sheets"
    if folder.is_symlink() or folder.resolve() != directory.resolve() / "cache/sheets":
        raise ValueError("无效的拼图缓存目录")
    pages = []
    for screen, frames in frame_groups(directory, per_scene):
        heights = {}
        for _, path in frames:
            with Image.open(path) as image:
                heights[path] = scaled_height(image, cell_w)
        for page, grid in plan_pages(frames, heights, cell_w, max_edge, min_cell_w, cols):
            pages.append((screen, page, grid))
    results = []
    for index, (screen, page, grid) in enumerate(pages, 1):
        if output:
            target = output.absolute()
            if len(pages) > 1:
                target = target.with_name(f"{target.stem}_{index:03d}{target.suffix}")
            if target.exists() or target.is_symlink():
                raise ValueError(f"已有同名导出文件：{target}")
        else:
            inputs = [(time, str(path.relative_to(directory)), path.stat().st_size, path.stat().st_mtime_ns)
                      for time, path in page]
            key = hashlib.sha256(repr((grid, quality, inputs)).encode()).hexdigest()[:16]
            target = folder / f"contact_{index:03d}_{key}.jpg"
        if target.is_symlink():
            raise ValueError(f"无效的输出文件：{target}")
        reused = False
        if target.is_file():
            try:
                with Image.open(target) as image:
                    image.load()
                    reused = image.size == (grid.width, grid.height)
            except OSError:
                pass
        if not reused:
            target.parent.mkdir(parents=True, exist_ok=True)
            sheet = draw_sheet(page, grid, cell_w)
            with NamedTemporaryFile(dir=target.parent, suffix=target.suffix, delete=False) as stream:
                temp = Path(stream.name)
            try:
                sheet.save(temp, quality=quality)
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        results.append(dict(path=str(target), frames=len(page), screen=screen, reused=reused,
                            start=page[0][0], end=page[-1][0], cols=grid.cols, rows=grid.rows,
                            width=grid.width, height=grid.height,
                            effective_cell_width=cell_w * min(max_edge, grid.long_edge) // grid.long_edge,
                            tokens_est=budget.image_tokens(grid.width, grid.height)))
    return dict(sheets=results, frames=sum(item["frames"] for item in results),
                tokens_est=sum(item["tokens_est"] for item in results), rule=budget.TOKEN_RULE)

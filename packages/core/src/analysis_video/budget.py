"""估算读取图片的上下文预算，并生成缩小副本。

只报告图片数量不足以估算模型成本。原始 1920×1080 图片每张约 1843 token，五分钟课程的 78~186 张图片约需 146k~349k token；一小时样例约需 1.08M~3.95M。

阅读副本长边设为 768px，约 442 token/张，成本约降为原来的 1/4.17。板书、公式、幻灯片正文经检查仍可读，外围界面细节可能损失；精查可打开 frames/ 中的原图。输出同时携带成本值及计算规则名称。

不由核心程序给图片划重要性等级：context.md 已提供停留时间，多数画面也只有一张图。额外评级会成为与变化检测竞争的第二套提取标准，重现已废弃 points.json 的问题。选择打开哪些图片由读取方决定。"""
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image

from . import cache
from .errors import CliError, EXIT_INPUT

# 阅读副本的长边；修改后需重新执行 frames 生成副本。
READ_LONG_EDGE = 768

# 阅读副本位于分析单元内，与 frames/ 原图同名，便于配对。
READ_DIRNAME = "cache/read"


def read_directory(out_dir: Path) -> Path:
    path = cache.directory(out_dir) / "read"
    if path.is_symlink() or path.resolve() != out_dir.resolve() / READ_DIRNAME:
        raise CliError(EXIT_INPUT, "unsafe-output-directory", f"不是分析目录内的普通目录：{path}")
    return path

# 同时输出 token 计算规则的名称，让使用其他模型的调用方能识别并忽略不适用的估计。仅在长边超过 1568px 时缩小，不能将较小副本放大到 1568px 再计算；否则 78 张图会从 34476 错算为 143754 token，诱使 Agent 不必要地提高检测阈值。
TOKEN_RULE = "长边超过 1568px 时先缩小至 1568px，再按（宽*高）/750 计算"
TOKEN_RULE_EN = "if the long edge exceeds 1568px shrink it to 1568px, then (w*h)/750"

_MAX_LONG_EDGE = 1568
_PIXELS_PER_TOKEN = 750


def image_tokens(width: int, height: int) -> int:
    """估算单张图片的 token，包含模型侧进一步缩小的影响。"""
    long_edge = max(width, height)
    if long_edge > _MAX_LONG_EDGE:
        scale = _MAX_LONG_EDGE / long_edge
        width, height = round(width * scale), round(height * scale)
    return (width * height) // _PIXELS_PER_TOKEN


def reduced_size(width: int, height: int, long_edge: int = READ_LONG_EDGE
                 ) -> tuple[int, int]:
    """计算阅读副本尺寸；原图较小时不放大，避免增加 token 却不增加有效信息。"""
    current = max(width, height)
    if current <= long_edge:
        return width, height
    scale = long_edge / current
    return round(width * scale), round(height * scale)


def summary(sizes: list[tuple[int, int]], long_edge: int = READ_LONG_EDGE) -> dict:
    """生成 metadata.json 的 images 区块。sizes 是缩小副本的实际尺寸；同时记录张数和 token，二者不能互相替代。"""
    return {
        "read_dir": READ_DIRNAME,
        "long_edge": long_edge,
        "count": len(sizes),
        "tokens": sum(image_tokens(w, h) for w, h in sizes),
        "rule": TOKEN_RULE,
    }


def cost(images: dict) -> dict:
    """从 images 区块提取读取方需要的数量和成本，放入结果 JSON 的 next 中，无需先打开元数据即可决定读取预算。"""
    return {"images": images["count"], "image_tokens": images["tokens"],
            "rule": images["rule"]}


def read_path(image: str, read_dir: str = READ_DIRNAME) -> str:
    """将原帧路径映射为同名阅读副本路径。使用“同文件名、不同目录”的规则，避免在元数据中重复保存两个路径后发生漂移。"""
    return f"{read_dir}/{Path(image).name}"


def thumbnail(out_dir: Path, image: Path, long_edge: int) -> tuple[Path, tuple[int, int], bool]:
    source = (out_dir / image).resolve()
    if (len(image.parts) != 2 or image.parts[0] != "frames" or image.suffix != ".jpg"
            or source != out_dir.resolve() / image or not source.is_file()):
        raise CliError(EXIT_INPUT, "invalid-frame-image", "请提供 context.md 中的 frames/<文件名>.jpg")
    directory = read_directory(out_dir)
    target = directory / image.name
    if target.is_symlink() or target.resolve() != directory.resolve() / image.name:
        raise CliError(EXIT_INPUT, "unsafe-output-directory", f"不是缓存目录内的普通文件：{target}")
    with Image.open(source) as original:
        size = reduced_size(*original.size, long_edge)
        if target.is_file() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
            try:
                with Image.open(target) as cached:
                    if cached.size == size:
                        cached.verify()
                        return target, size, True
            except (OSError, SyntaxError):
                pass
        directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            original.convert("RGB").resize(size, Image.Resampling.LANCZOS).save(
                temporary, format="JPEG", quality=90)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return target, size, False

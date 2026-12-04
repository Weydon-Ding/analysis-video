"""读取人工标记作为报告初始数据；浏览器的修改通过 JSON 导出回到文件。"""
import hashlib
import json
import math
from pathlib import Path


def load(unit: Path, source: dict) -> tuple[str, list[dict], list[str]]:
    identity = json.dumps([str(Path(source["file"]).resolve()), float(source["duration"])], ensure_ascii=False)
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    root = unit.parent.parent if unit.parent.name == "runs" else unit
    path = root / "user_flags.json"
    if not path.is_file():
        return key, [], []
    try:
        with path.open("rb") as file:
            raw = file.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError("文件超过 4 MiB")
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("flags"), list) or len(data["flags"]) > 10000:
            raise ValueError("需要 flags 数组，最多 10000 条")
        if data.get("source_key") and data["source_key"] != key:
            raise ValueError("标记属于另一视频")
        flags = {}
        for flag in data["flags"]:
            if (not isinstance(flag, dict) or type(flag.get("time")) not in (int, float)
                    or not math.isfinite(flag["time"]) or not 0 <= flag["time"] <= source["duration"]
                    or not isinstance(flag.get("note", ""), str) or len(flag.get("note", "")) > 1000):
                raise ValueError("标记包含无效时间或备注")
            time = min(source["duration"], round(flag["time"], 2))
            flags.setdefault(time, {"time": time, "note": flag.get("note", "")})
        return key, [flags[t] for t in sorted(flags)], []
    except (OSError, ValueError, UnicodeError, OverflowError) as exc:
        return key, [], [f"未载入 user_flags.json：{exc}"]

"""退出码及 stdout JSON 协议。

stdout 仅输出一个结果 JSON，避免调用方截断；日志和进度全部写 stderr。调用方应能仅按退出码分支处理。"""
import json
import sys

EXIT_OK = 0        # 成功。
EXIT_INTERNAL = 1  # 内部错误：程序缺陷或意外失败。
EXIT_INPUT = 2     # 输入或参数错误，例如文件缺失、未知选项、无效区间。
EXIT_ORDER = 3     # 阶段顺序错误：前置阶段未完成，强制串行执行。
# 当前操作需要的依赖或环境缺失。可选 STT、matplotlib 未安装本身不是错误，doctor 会正常报告能力并退出 0。仅在需要语音转录却无后端、模型下载失败、请求图表却无 matplotlib，或 doctor 发现必需模块缺失时使用此退出码。
EXIT_DEPS = 4


class CliError(Exception):
    def __init__(self, code: int, kind: str, message: str, hint: str | None = None,
                 details: dict | list | None = None):
        super().__init__(message)
        self.code = code
        self.kind = kind
        self.hint = hint
        self.details = details

    def as_json(self) -> dict:
        err: dict = {"kind": self.kind, "message": str(self)}
        if self.hint:
            err["hint"] = self.hint
        if self.details is not None:
            err["details"] = self.details
        return {"ok": False, "error": err}


def emit(payload: dict) -> None:
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)

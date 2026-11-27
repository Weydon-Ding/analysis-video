"""Git installation sources shared by the CLI and generated agent instructions."""

REPOSITORY_URL = "https://github.com/Weydon-Ding/analysis-video"
CORE_SOURCE = f"git+{REPOSITORY_URL}.git@main#subdirectory=packages/core"


def requirement(extra: str | None = None) -> str:
    name = f"analysis-video[{extra}]" if extra else "analysis-video"
    return f"{name} @ {CORE_SOURCE}"

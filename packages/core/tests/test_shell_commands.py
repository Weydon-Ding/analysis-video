import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from analysis_video import cli


def test_generated_command_roundtrips_paths_through_host_shell(tmp_path):
    video = tmp_path / "视频's $x & [1] `x.mp4"
    out = tmp_path / "output's $x & [2] `x"
    capture = tmp_path / "capture.py"
    capture.write_text("import json,sys; print(json.dumps(sys.argv[1:]))", encoding="utf-8")
    command = cli.stage_command("report", video, out) + " --run full"
    executable = cli.shell_arg(sys.executable) + " " + cli.shell_arg(capture)
    command = command.replace("analysis-video", executable, 1)
    if os.name == "nt":
        shell = shutil.which("pwsh") or shutil.which("powershell")
        if not shell:
            pytest.skip("PowerShell 不可用")
        encoded = base64.b64encode(("& " + command).encode("utf-16-le")).decode()
        args = [shell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
    else:
        args = ["/bin/sh", "-c", command]
    result = subprocess.run(args, capture_output=True, check=True, timeout=30)
    assert json.loads(result.stdout) == ["report", str(video), "--out", str(out), "--run", "full"]

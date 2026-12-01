import copy
import io
import json
import socket
import threading
import wave
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.client import IncompleteRead
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest

from analysis_video import cli, manifest, stt
from analysis_video.errors import CliError
from analysis_video.stt import backend_asr as asr
from packages.core.tests.test_stt_optional import SRT, _write_video


PAYLOAD = {"language": "chinese", "text": "你好，世界", "segments": [
    {"start": 0.2, "end": 1.4, "text": "你好，世界", "words": [
        {"start": 0.2, "end": 0.7, "word": "你好"},
        {"start": 0.8, "end": 1.4, "word": "世界"}]}]}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in ("ANALYSIS_VIDEO_STT", "ANALYSIS_VIDEO_ASR_URL",
                "ANALYSIS_VIDEO_ASR_API_KEY", "ANALYSIS_VIDEO_ASR_TIMEOUT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")


@pytest.fixture
def server():
    state = {"requests": [], "status": 200, "payload": copy.deepcopy(PAYLOAD)}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            message = BytesParser(policy=policy.default).parsebytes(
                f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + data)
            state["requests"].append({"path": self.path, "headers": self.headers,
                                      "parts": list(message.iter_parts())})
            raw = state.get("raw", json.dumps(state["payload"]).encode())
            self.send_response(state["status"])
            if state["status"] == 307:
                self.send_header("Location", "/other")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}"
    try:
        yield state
    finally:
        httpd.shutdown()
        httpd.server_close()
        worker.join()


def test_real_multipart_upload_and_legacy_nested_words(server, monkeypatch):
    monkeypatch.setenv("ANALYSIS_VIDEO_ASR_API_KEY", "test-secret")
    result = asr.transcribe(np.array([-1., 0., 0.5, 1.], dtype=np.float32),
                            language="zh", url=server["url"] + "/proxy/")
    req, = server["requests"]
    assert urlsplit(req["path"]).path == "/proxy/asr"
    assert parse_qs(urlsplit(req["path"]).query) == {
        "task": ["transcribe"], "output": ["json"], "encode": ["true"],
        "word_timestamps": ["true"], "language": ["zh"]}
    assert req["headers"]["X-API-Key"] == "test-secret"
    part, = req["parts"]
    assert part.get_param("name", header="Content-Disposition") == "audio_file"
    assert part.get_filename() == "audio.wav"
    with wave.open(io.BytesIO(part.get_payload(decode=True))) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) == (1, 16000, 2)
        assert np.frombuffer(wav.readframes(4), dtype="<i2").tolist() == [-32768, 0, 16384, 32767]
    assert result["backend"] == "whisper-asr" and result["device"] == "remote"
    assert result["model"] == "server-configured"
    assert result["source"]["language"] == "zh"
    assert result["words"][1] == {"word": "世界", "start": 0.8, "end": 1.4}
    assert "test-secret" not in json.dumps(result)


def test_modern_top_level_words_and_unaligned_words():
    data = copy.deepcopy(PAYLOAD)
    data["words"] = [{"word": "你好", "start": 0.2, "end": 0.7}, {"word": "未对齐"}]
    data["segments"][0]["speaker"] = "SPEAKER_00"
    result = asr.normalize_response(data, "http://localhost:9000/asr")
    assert len(result["words"]) == 1
    assert result["segments"][0]["speaker"] == "SPEAKER_00"
    assert any("1 个缺少时间戳" in note for note in result["source"]["notes"])


@pytest.mark.parametrize("payload", [[], {"text": "无时间戳"},
    {"text": "无时间戳", "segments": []},
    {"segments": [{"start": -1, "end": 2, "text": "a"}]},
    {"segments": [{"start": 2, "end": 1, "text": "a"}]},
    {"segments": [{"start": float("nan"), "end": 2, "text": "a"}]},
    {"segments": [{"start": True, "end": 2, "text": "a"}]},
    {"segments": [None]}])
def test_bad_response_cannot_produce_alignment(payload):
    with pytest.raises(CliError, match="时间戳"):
        asr.normalize_response(payload, "http://localhost/asr")


def test_empty_speech_is_valid():
    result = asr.normalize_response({"segments": [], "text": ""}, "http://localhost/asr")
    assert result["segments"] == result["words"] == []
    assert result["text"] == ""


@pytest.mark.parametrize("url", ["", "file:///tmp/foo", "http://user:secret@host",
    "http://host?key=secret", "http://host/#key", "http://host:bad", "http://host/\nsecret"])
def test_reject_invalid_endpoint_without_leaking_secrets(url):
    with pytest.raises(CliError) as exc:
        asr.configuration(url)
    assert exc.value.kind == "asr-url-invalid"
    assert "secret" not in json.dumps(exc.value.as_json())


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "bad"])
def test_invalid_timeout(value, monkeypatch):
    monkeypatch.setenv("ANALYSIS_VIDEO_ASR_TIMEOUT", value)
    with pytest.raises(CliError) as exc:
        asr.configuration("http://localhost:9000")
    assert exc.value.kind == "asr-timeout-invalid"


@pytest.mark.parametrize("status", [401, 404, 413, 422, 500, 503, 307])
def test_http_errors_never_retry_redirect_or_echo_server_secrets(server, status):
    server.update(status=status, payload={"detail": "secret reflected by server"})
    with pytest.raises(CliError) as exc:
        asr.transcribe(np.zeros(10), url=server["url"])
    assert exc.value.details == {"status": status}
    assert "secret" not in json.dumps(exc.value.as_json())
    assert len(server["requests"]) == 1


def test_bad_json(server):
    server["raw"] = b"not json"
    with pytest.raises(CliError) as exc:
        asr.transcribe(np.zeros(10), url=server["url"])
    assert exc.value.kind == "asr-response-invalid"


@pytest.mark.parametrize("failure", [socket.timeout(), IncompleteRead(b"partial")])
def test_timeout_and_disconnect_are_structured(monkeypatch, failure):
    class Opener:
        def open(self, *args, **kwargs):
            assert kwargs["timeout"] == 0.1
            raise failure
    monkeypatch.setattr(asr.request, "build_opener", lambda *a: Opener())
    with pytest.raises(CliError) as exc:
        asr.transcribe(np.zeros(10), url="http://localhost:9000", timeout=0.1)
    assert exc.value.kind == "asr-unavailable"


def test_remote_does_not_require_or_auto_select_local_models(monkeypatch):
    monkeypatch.setattr(stt, "find_spec", lambda name: None)
    monkeypatch.setenv("ANALYSIS_VIDEO_ASR_URL", "http://localhost:9000")
    assert stt.preferred_backend() is None
    assert stt.installed_backends() == ()
    assert stt.resolve_backend("whisper-asr") == "whisper-asr"
    with pytest.raises(CliError):
        stt.resolve_backend("auto")


def test_remote_pipeline_alignment_report_review_and_cache(server, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(stt, "find_spec", lambda name: None)
    video = tmp_path / "教学.mp4"
    _write_video(video)
    args = ["analyze", str(video), "--stt-backend", "whisper-asr",
            "--asr-url", server["url"], "--asr-timeout", "30", "--language", "zh"]
    assert cli.main(args) == 0
    output = json.loads(capsys.readouterr().out)
    root = tmp_path / "教学.mp4.analysis"
    result = json.loads((root / "transcript.json").read_text(encoding="utf-8"))
    assert result["text"] == PAYLOAD["text"]
    assert result["source"]["language"] == "zh"
    assert PAYLOAD["text"] in (root / "runs/full/context.md").read_text(encoding="utf-8")
    assert (root / "runs/full/report.html").is_file()
    assert output["next"]["do"] == "read"
    assert "review" in output["next"]["command"]
    transcribe = output["stages"][1]
    assert transcribe["device"] == "remote" and transcribe["model_size"] is None
    assert cli.main(args) == 0
    capsys.readouterr()
    assert len(server["requests"]) == 1


def test_subtitle_priority_never_contacts_remote(server, tmp_path, capsys):
    video = tmp_path / "lecture.mkv"
    _write_video(video)
    video.with_suffix(".srt").write_text(SRT, encoding="utf-8")
    assert cli.main(["transcribe", str(video), "--stt-backend", "whisper-asr",
                     "--asr-url", server["url"]]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["source_kind"] == "sidecar"
    assert server["requests"] == []


def test_forced_failure_preserves_existing_transcript(server, tmp_path, monkeypatch, capsys):
    video = tmp_path / "lecture.mkv"
    _write_video(video)
    monkeypatch.setenv("ANALYSIS_VIDEO_STT", "whisper-asr")
    monkeypatch.setenv("ANALYSIS_VIDEO_ASR_URL", server["url"] + "/asr")
    args = ["transcribe", str(video)]
    assert cli.main(args) == 0
    capsys.readouterr()
    root = tmp_path / "lecture.mkv.analysis"
    original = (root / "transcript.json").read_bytes()
    original_state = (root / "state.json").read_bytes()
    server["payload"] = {"text": "没有时间戳的错误响应"}
    assert cli.main([*args, "--force"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "asr-response-invalid"
    assert (root / "transcript.json").read_bytes() == original
    assert (root / "state.json").read_bytes() == original_state
    assert all(urlsplit(req["path"]).path == "/asr" for req in server["requests"])


def test_failed_remote_does_not_commit_transcript(server, tmp_path, capsys):
    video = tmp_path / "lecture.mkv"
    _write_video(video)
    server["status"] = 503
    assert cli.main(["transcribe", str(video), "--stt-backend", "whisper-asr",
                     "--asr-url", server["url"]]) == 4
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "asr-http-error"
    root = tmp_path / "lecture.mkv.analysis"
    assert not manifest.is_done(manifest.load_state(root), "transcribe")
    assert not (root / "transcript.json").exists()


def test_doctor_only_checks_configuration(monkeypatch, capsys):
    monkeypatch.setenv("ANALYSIS_VIDEO_STT", "whisper-asr")
    monkeypatch.setenv("ANALYSIS_VIDEO_ASR_URL", "http://localhost:9000/asr")
    monkeypatch.setenv("ANALYSIS_VIDEO_ASR_API_KEY", "never-print-this")
    monkeypatch.setattr(stt, "find_spec", lambda name: None)
    assert cli.main(["doctor"]) == 0
    raw = capsys.readouterr().out
    cap = json.loads(raw)["capabilities"]["speech-recognition"]
    assert cap["resolved_backend"] == "whisper-asr"
    assert cap["available"] and cap["remote"]["configured"]
    assert cap["remote"]["reachable"] is None
    assert "never-print-this" not in raw

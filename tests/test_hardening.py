"""Small defences against hostile or broken servers and feeds."""

import http.client
import sys
from pathlib import Path

import pytest

from lab.clients import llamacpp as llamacpp_module
from lab.clients import make_client
from lab.core.types import ServerInfo
from lab.runner.batch import BatchError, check_name
from lab.runner.preflight import Report, describe
from lab.tasks.internships import collector


def test_server_strings_cannot_drive_the_terminal():
    evil = "m\x1b]0;pwned\x07\x1b[2J\r\n"
    info = ServerInfo(client="lmstudio", reachable=True, model_id=evil, engine=evil, engine_version=evil)
    text = describe(Report(info, [f"server not reachable: {evil}"], []), "tune")
    assert all(c.isprintable() or c == "\n" for c in text) and "\n\n" not in text


def _llama(monkeypatch, url, model_path):
    replies = {"/health": {}, "/props": {"model_path": model_path}, "/v1/models": {"data": [{"id": "m"}]}}
    monkeypatch.setattr(llamacpp_module, "get_json", lambda u, *a: (200, replies[u.removeprefix(url)]))
    touched = []
    monkeypatch.setattr(Path, "is_file", lambda self: touched.append(str(self)) or True)
    monkeypatch.setattr(Path, "resolve", lambda self, *a: self)
    return llamacpp_module.LlamaCppClient(url).server_info(), touched


@pytest.mark.parametrize("url,path", [
    ("http://localhost:8080", r"\\attacker\share\m.gguf"),
    ("http://localhost:8080", "//attacker/share/m.gguf"),
    ("http://localhost:8080", "\\/attacker/share/m.gguf"),
    ("http://localhost:8080", r"\??\UNC\attacker\share\m.gguf"),
    ("http://10.0.0.5:8080", r"C:\models\m.gguf"),
])
def test_llamacpp_does_not_open_paths_a_server_could_abuse(monkeypatch, url, path):
    info, touched = _llama(monkeypatch, url, path)
    assert info.model_path is None and touched == []


def test_llamacpp_still_hashes_a_local_model(monkeypatch):
    info, _ = _llama(monkeypatch, "http://127.0.0.1:8080", r"C:\models\m.gguf")
    assert info.model_path == str(Path(r"C:\models\m.gguf"))


@pytest.mark.parametrize("name", ["lmstudio", "llamacpp"])
def test_plain_http_to_another_machine_is_warned_about(capsys, name):
    make_client(name, {name: {"url": "http://10.0.0.5:1", "lms": ""}})
    assert "not encrypted" in capsys.readouterr().err
    make_client(name, {name: {"url": "http://localhost:1", "lms": ""}})
    make_client(name, {name: {"url": "https://example.com", "lms": ""}})
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("payload", ["text", 7, [1, 2], True, None, {"jobs": "x"}, {"jobs": [1, "a", None]}])
def test_a_feed_that_is_not_the_expected_shape_is_skipped(payload):
    for source in ("greenhouse", "lever", "ashby"):
        assert collector.parse_feed(source, "c", payload) == []


def test_a_truncated_response_does_not_stop_collection():
    def transport(url, headers):
        raise http.client.IncompleteRead(b"half")

    assert collector.Fetcher(transport=transport, sleep=lambda s: None).get_json("https://x/y") is None


@pytest.mark.parametrize("name", ["batch\n", "nul\n"])
def test_a_batch_name_cannot_end_in_a_newline(name):
    with pytest.raises(BatchError):
        check_name(name)

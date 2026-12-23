"""The Pi adapter against a scripted model. Needs:
npm ci --ignore-scripts --prefix lab/harnesses/pi_node"""

import json
import shutil
import subprocess

import pytest

from harness_helpers import FIXED, bugfix_bench, call, run, tool_results, variant
from lab.clients.fake import FakeClient
from lab.core.config import repo_root, work_root
from lab.core.harness import load_config
from lab.core.types import ClientError, ContextOverflow

def _module(config):
    import importlib.util

    spec = importlib.util.spec_from_file_location("pi_hooks_under_test", config.directory / "hooks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installed = _module(load_config("pi")).installed_version()
pytestmark = [pytest.mark.slow, pytest.mark.skipif(installed is None, reason="Pi is not installed")]


def test_reads_fixes_and_tests_the_fixture():
    client = FakeClient([
        call("read_file", path="src/format.ts"), call("write_file", path="src/format.ts", content=FIXED),
        call("run_typecheck"), call("run_tests"), "Fixed.",
    ])
    rows, entries = run("pi", bugfix_bench(), client)
    assert rows[0]["passed"] is True, rows[0]["details"]
    assert rows[0]["steps"] == 5 and rows[0]["tokens_written"] is not None
    assert [ok for _, ok, _ in tool_results(entries)] == [True] * 4
    first = client.requests[0]
    # Same model settings as every other harness, whatever Pi itself asked for.
    config = load_config("pi")
    assert (first.max_tokens, first.temperature, first.thinking) == (config.max_tokens, 0.0, False)
    assert first.seed is not None
    assert [t.name for t in first.tools] == ["list_files", "search", "read_file", "edit_file",
                                             "write_file", "run_typecheck", "run_tests"]
    system = first.messages[0]
    assert system.role == "system" and "read_file" in system.content and "<docs>" not in system.content
    # Pi feeds tool output back to the model, and works in an empty folder, not the task copy.
    assert "names.length - 2" in client.requests[1].messages[-1].content
    assert "Project files" not in system.content


def test_outside_the_workspace_and_pi_built_in_tools_are_unavailable(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET", encoding="utf-8")
    client = FakeClient([
        call("read_file", path=str(secret)),
        call("read_file", path="../../../secret.txt"),
        call("write_file", path="C:/Windows/Temp/x.ts", content="x"),
        call("bash", command=f"type {secret}"),
        call("read", path=str(secret)),
        call("write", path=str(tmp_path / "made.txt"), content="x"),
        "done",
    ])
    rows, entries = run("pi", bugfix_bench(), client)
    results = tool_results(entries)
    assert [name for name, _, _ in results] == ["read_file", "read_file", "write_file"]
    assert all(not ok and output.startswith("Denied") for _, ok, output in results)
    everything = json.dumps([[m.content for m in r.messages] for r in client.requests])
    assert "TOPSECRET" not in everything and not (tmp_path / "made.txt").exists()
    assert "not found" in client.requests[-1].messages[-1].content  # Pi has no `write` tool
    assert rows[0]["error_type"] == "no_change"


def test_context_files_and_project_config_are_not_loaded():
    root = work_root()
    root.mkdir(parents=True, exist_ok=True)
    for name in ("AGENTS.md", "CLAUDE.md"):
        (root / name).write_text("PLANTED-INSTRUCTION", encoding="utf-8")
    (root / ".pi").mkdir()
    (root / ".pi" / "SYSTEM.md").write_text("PLANTED-SYSTEM", encoding="utf-8")
    client = FakeClient(["done"])
    run("pi", bugfix_bench(), client)
    assert "PLANTED" not in json.dumps([m.content for m in client.requests[0].messages])
    assert not list(root.glob("pi-*"))  # the temporary config folder is removed


def test_environment_and_node_flags(tmp_path, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "sk-secret")
    module = _module(load_config("pi"))
    env = module.environment(tmp_path, tmp_path / "agent", "http://127.0.0.1:1", "token")
    assert "SOME_API_KEY" not in env and env["PATH"] == "" and env["HOME"].startswith(str(tmp_path))
    node = shutil.which("node")
    # The sandbox Pi runs in: no child processes, no reading outside what is listed.
    probe = "require('child_process').execSync('cmd /c echo hi')"
    done = subprocess.run([node, "--permission", "-e", probe], capture_output=True)
    assert done.returncode != 0 and b"ERR_ACCESS_DENIED" in done.stderr


def test_step_limit_grades_the_workspace(tmp_path):
    harness = variant(tmp_path, "pi", max_steps="2")
    client = FakeClient([call("read_file", path="src/format.ts"),
                         call("write_file", path="src/format.ts", content=FIXED)])
    rows, _ = run(harness, bugfix_bench(), client)
    assert rows[0]["status"] == "done" and rows[0]["passed"] is True and rows[0]["steps"] == 2


def test_timeout_kills_pi(tmp_path):
    import time

    harness = variant(tmp_path, "pi", timeout_s="8")

    def slow(request):
        time.sleep(10)
        return "late"

    rows, _ = run(harness, bugfix_bench(), FakeClient(slow))
    assert rows[0]["error_type"] == "timeout"


def test_client_error_is_an_infrastructure_error():
    rows, _ = run("pi", bugfix_bench(), FakeClient([ClientError("server down")]))
    assert rows[0]["status"] == "infra_error" and "server down" in rows[0]["details"]["infra"]


def test_context_overflow_lets_pi_compact_or_counts_as_overflow():
    def always(request):
        return ContextOverflow("too long")

    rows, _ = run("pi", bugfix_bench(), FakeClient(always))
    assert rows[0]["status"] == "done" and rows[0]["error_type"] == "context_overflow", rows[0]["details"]


def test_a_missing_or_wrong_install_is_not_blamed_on_the_model(tmp_path):
    harness = variant(tmp_path, "pi", pi_version='"0.0.0"')
    rows, _ = run(harness, bugfix_bench(), FakeClient(["x"]))
    assert rows[0]["status"] == "infra_error" and "npm ci" in rows[0]["details"]["infra"]


def test_stale_temporary_folders_are_swept():
    hooks = _module(load_config("pi"))
    root = work_root()
    dead, alive, fresh = root / "pi-dead", root / "pi-alive", root / "pi-fresh"
    for folder in (dead, alive, fresh):
        folder.mkdir(parents=True)
    process = subprocess.Popen([shutil.which("node"), "-e", ""])
    process.wait()
    (dead / "owner").write_text(str(process.pid))
    import os

    (alive / "owner").write_text(str(os.getpid()))
    hooks.sweep_stale(root)
    assert not dead.exists() and alive.exists() and fresh.exists()

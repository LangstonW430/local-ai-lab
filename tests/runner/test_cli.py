import pytest

from fakes import Bench, write_harness
from lab import cli as lab_cli
from lab.runner import cli as runner_cli
from lab.storage import Store


@pytest.fixture(autouse=True)
def fake_bench(monkeypatch):
    monkeypatch.setattr(runner_cli, "get_bench", lambda bench_id: Bench())


def test_run_and_preflight_with_the_fake_client(tmp_path, capsys):
    harness = write_harness(tmp_path, "plain")
    common = ["--bench", "study", "--harness", harness, "--client", "fake"]
    assert lab_cli.main(["preflight", *common]) == 0
    assert "OK" in capsys.readouterr().out
    assert lab_cli.main(["run", *common, "--batch", "cli", "--task", "task-1", "--task", "task-2"]) == 0
    assert "pass rate 0% (mean over 2 tasks; 0/2" in capsys.readouterr().out
    with Store() as store:
        assert [r["task_id"] for r in store.query_runs()] == ["task-1", "task-2"]


def test_locked_and_anthropic_are_refused_without_their_flags(tmp_path, capsys, monkeypatch):
    harness = write_harness(tmp_path, "plain")
    common = ["run", "--bench", "study", "--harness", harness, "--batch", "x"]
    assert lab_cli.main([*common, "--split", "locked", "--client", "fake"]) == 2
    assert "--allow-locked" in capsys.readouterr().err
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert lab_cli.main([*common, "--client", "anthropic", "--max-cost-usd", "1"]) == 2
    assert "--use-anthropic" in capsys.readouterr().err


def test_anthropic_is_not_used_without_confirmation(tmp_path, capsys, monkeypatch):
    harness = write_harness(tmp_path, "plain")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    args = ["run", "--bench", "study", "--harness", harness, "--batch", "x", "--client", "anthropic",
            "--use-anthropic", "--max-cost-usd", "1"]
    assert lab_cli.main(args) == 2
    out = capsys.readouterr()
    assert "Estimate" in out.out and "not confirmed" in out.err


def test_the_anthropic_cap_covers_earlier_sessions_of_a_batch(tmp_path, capsys, monkeypatch, isolated_lab):
    harness = write_harness(tmp_path, "plain")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    (isolated_lab / "data").mkdir()
    (isolated_lab / "data" / "anthropic_spend.json").write_text('{"x": 0.75}', encoding="utf-8")
    args = ["run", "--bench", "study", "--harness", harness, "--batch", "x", "--client", "anthropic",
            "--use-anthropic", "--max-cost-usd", "1"]
    assert lab_cli.main(args) == 2
    assert "Already spent on this batch: $0.7500" in capsys.readouterr().out

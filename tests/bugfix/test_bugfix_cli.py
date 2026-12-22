import pytest

from lab.cli import build_parser, main
from lab.core.config import locked_dir
from lab.tasks.bugfix import cli, loader, validate


def test_locked_validation_needs_the_flag(capsys):
    assert main(["bugfix", "validate", "--split", "locked"]) == 2
    assert "--allow-locked" in capsys.readouterr().err


@pytest.mark.parametrize("split,task_id", [("check", "c01"), ("locked", "l01")])
def test_private_splits_print_no_detail(monkeypatch, capsys, tmp_path, split, task_id):
    report = validate.Report(task_id)
    report.add("reference fails", "SECRET-TEST-NAME")
    monkeypatch.setattr(loader, "task_dirs", lambda s, root=None: [tmp_path / task_id])
    monkeypatch.setattr(validate, "validate_task", lambda *a: report)
    monkeypatch.setattr(validate, "check_set", lambda *a: [])
    monkeypatch.setattr(cli.sandbox, "toolchain_modules", lambda: None)
    flags = ["--allow-locked"] if split == "locked" else []
    args = build_parser().parse_args(["bugfix", "validate", "--split", split, *flags])
    assert args.func(args) == 1
    out = capsys.readouterr().out
    assert "SECRET" not in out
    assert (task_id in out) == (split == "locked")
    if split == "locked":
        assert "bugfix validate" in (locked_dir() / "access.log").read_text()

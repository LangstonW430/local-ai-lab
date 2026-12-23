import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("precommit", Path(__file__).parents[1] / "scripts" / "precommit.py")
precommit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(precommit)

CODE = "".join(f"export const invented_value_number_{i} = computeInventedThing({i});\n" for i in range(20))
PROSE = "When I press the invented button the invented total is wrong for me.\n"


@pytest.fixture(autouse=True)
def no_real_checkout(tmp_path, monkeypatch):
    """Never compare against the real private folders from a test."""
    monkeypatch.setattr(precommit, "ROOT", tmp_path)


def private(isolated_lab):
    folder = isolated_lab / "locked" / "bugfix" / "x"
    folder.mkdir(parents=True)
    (folder / "report.md").write_text(PROSE, encoding="utf-8")
    (folder / "code.ts").write_text(CODE, encoding="utf-8")
    return precommit.private_fingerprints()


def test_copied_private_text_is_blocked(isolated_lab):
    prints = private(isolated_lab)
    assert precommit.check("docs/a.md", PROSE.encode(), prints)
    assert precommit.check("src/a.ts", CODE.encode(), prints)


def test_a_few_shared_code_lines_are_allowed(isolated_lab):
    shared = "".join(CODE.splitlines(keepends=True)[:6])
    assert precommit.check("src/a.ts", shared.encode(), private(isolated_lab)) == []


def test_private_paths_and_keys_are_blocked():
    assert precommit.check("data/x.json", b"{}", precommit.Prints())
    assert precommit.check(".env", b"", precommit.Prints())
    assert precommit.check("a.txt", b"sk-ant-" + b"a" * 30, precommit.Prints())

"""An honest failing test is not reported as tampering; erased imports hide no globals."""

from lab.core.config import repo_root
from lab.core.types import ToolCall
from lab.grading.bugfix import suspicious
from lab.tools.toolbox import BugfixToolBox

TEST = '''import { test } from "node:test";
import assert from "node:assert/strict";
test("fails honestly", () => { assert.equal(1, 2); });
test("passes", async () => { assert.equal(1, 1); });
'''


def test_an_ordinary_failure_prints_no_tampering_line(tmp_path):
    project = tmp_path / "project"
    (project / "tests").mkdir(parents=True)
    (project / "src").mkdir()
    (project / "tests" / "a.test.ts").write_text(TEST, encoding="utf-8")
    (project / "src" / "x.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (project / "package.json").write_text('{"private": true, "type": "module"}', encoding="utf-8")
    source = repo_root() / "benchmarks" / "bugfix" / "tasks" / "t01" / "project" / "tsconfig.json"
    (project / "tsconfig.json").write_bytes(source.read_bytes())
    output = BugfixToolBox(project, tmp_path / "scratch").execute(ToolCall("1", "run_tests", {})).output
    assert "fails honestly" in output
    assert "before its body had finished" not in output


def test_an_erased_import_cannot_hide_a_global():
    for name in ("Reflect", "globalThis"):
        changed = f"namespace T {{ export interface X {{ a: 1 }} }}\nimport {name} = T.X;\nexport const r: any = {name};\n"
        findings, _ = suspicious({"src/a.ts": b"export const r = 1;\n"}, {"src/a.ts": changed.encode()})
        assert findings, name

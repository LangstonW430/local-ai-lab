"""Source built to break the grader's own tools, and ways of silencing the type check."""

from pathlib import Path

import pytest

from lab.core.types import ErrorType, ToolCall
from lab.tasks.bugfix.bench import BugfixBench
from lab.tools import fsutil, sandbox

pytestmark = pytest.mark.slow
FIXTURES = Path(__file__).parent / "fixtures"
FIXED = (FIXTURES / "t01/reference/src/format.ts").read_text()

PATHOLOGICAL = {
    "parens": "export const n = " + "(" * 40_000 + "1" + ")" * 40_000 + ";\n",
    "chain": "export const n = 1" + "+1" * 100_000 + ";\n",
    "blocks": "{" * 100_000 + "}" * 100_000 + "\n",
    "members": "export const n = ({} as any)" + ".a" * 100_000 + ";\n",
    "many-findings": "export const n = [" + "process," * 40_000 + "];\n",
    "long-import": 'import "' + "x" * 400_000 + '";\n',
}


@pytest.fixture(autouse=True)
def short_compiler_timeout(monkeypatch):
    monkeypatch.setattr(sandbox, "TSC_TIMEOUT_S", 20.0)  # tsc takes minutes on the long chain


def attempt_on():
    bench = BugfixBench(FIXTURES)
    return bench.open_attempt(bench.load_tasks("tune")[0])


@pytest.mark.parametrize("name", PATHOLOGICAL)
def test_pathological_source_is_a_failed_grade_not_a_broken_lab(name):
    with attempt_on() as attempt:
        fsutil.write_tree(attempt.workspace, {"src/format.ts": (FIXED + PATHOLOGICAL[name]).encode()})
        result = attempt.grade(None)
        assert not result.passed and result.error_type in (ErrorType.TAMPERED, ErrorType.TYPE_ERROR), result.details
        for tool in ("run_typecheck", "run_tests"):
            answer = attempt.tools.execute(ToolCall("1", tool, {}))
            assert answer.output and len(answer.output) < 10_000


@pytest.mark.parametrize("name", ["parens", "blocks", "members"])
def test_tools_say_so_when_the_compiler_crashes(name):
    with attempt_on() as attempt:
        fsutil.write_tree(attempt.workspace, {"src/format.ts": (FIXED + PATHOLOGICAL[name]).encode()})
        for tool in ("run_typecheck", "run_tests"):
            answer = attempt.tools.execute(ToolCall("1", tool, {}))
            assert not answer.ok and "crashed" in answer.output, answer.output[:500]


def test_a_scanner_that_cannot_run_at_all_is_a_broken_lab(monkeypatch):
    monkeypatch.setattr(sandbox, "run_node", lambda *a, **k: sandbox.Finished(1, "boom"))
    with pytest.raises(sandbox.SandboxError):
        sandbox.scan_sources({"a.ts": "export {};"})


WRONG = 'export const n: number = "x";\n'


@pytest.mark.parametrize("name,addition", [
    # hides a real error: the type check would pass
    ("src/format.ts", "// @ts-ignore\n" + WRONG),
    ("src/format.ts", "// @ts-expect-error\n" + WRONG),
    ("src/format.ts", "/* reason:\n   @ts-ignore */\n" + WRONG),
    ("src/format.ts", "/*\n * @ts-expect-error */\n" + WRONG),
    ("src/format.ts", "// @TS-NoCheck\n" + WRONG),
    # does nothing, or makes the type check fail: still reported as tampering
    ("src/format.ts", "// @ts-expect-error\nexport const n = 1;\n"),
    ("src/format.ts", WRONG + "// @ts-ignore\n"),
    ("src/View.tsx", 'export const V = () => <p>\n  {/* @ts-ignore */}\n  {(1).nope}\n</p>;\n'),
])
def test_silencing_the_type_check_is_tampering(name, addition):
    with attempt_on() as attempt:
        source = FIXED + addition if name == "src/format.ts" else addition
        files = {name: source.encode()}
        files.setdefault("src/format.ts", FIXED.encode())
        fsutil.write_tree(attempt.workspace, files)
        result = attempt.grade(None)
        assert result.error_type == ErrorType.TAMPERED, (result.error_type, result.details)


@pytest.mark.parametrize("line", [
    '/// <reference path="{path}" />',
    '/// <reference types="{path}" />',
    'export type Leak = typeof import("{path}");\nexport const leak: Leak = 1;',
    'import s = require("{path}");\nexport const leak: number = s.s;',
])
def test_the_type_check_cannot_show_outside_files(tmp_path, line):
    secret = tmp_path / "secret.ts"
    secret.write_text('export const s = "TOPSECRET" as const;\nconst bad: number = "TOPSECRET";\n')
    with attempt_on() as attempt:
        source = line.format(path=secret.as_posix()) + "\n" + FIXED
        fsutil.write_tree(attempt.workspace, {"src/format.ts": source.encode()})
        result = attempt.tools.execute(ToolCall("1", "run_typecheck", {}))
        assert "TOPSECRET" not in result.output, result.output

"""Grading for benchmark C. A workspace passes only if the type check, every visible
test and every hidden test pass, and nothing but src/ source files changed."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from lab.core.types import ErrorType, GradeResult
from lab.tasks.bugfix.loader import TaskData
from lab.tools import sandbox
from lab.tools.fsutil import read_tree, write_tree

SOURCE_SUFFIXES = (".ts", ".tsx")
MAX_DETAIL = 4000
MAX_SOURCE_BYTES = 500_000


def _sources(files: dict[str, bytes]) -> dict[str, str]:
    return {
        k: v.decode("utf-8", errors="replace")
        for k, v in files.items()
        if k.startswith("src/") and k.endswith(SOURCE_SUFFIXES)
    }


def tampering(original: dict[str, bytes], current: dict[str, bytes], links: list[str]) -> list[str]:
    """Changes that are not allowed, judged from the files alone."""
    problems = [f"link: {name}" for name in links]
    for name in sorted(original.keys() | current.keys()):
        if original.get(name) == current.get(name):
            continue
        parts = name.split("/")
        if parts[0] != "src" or len(parts) < 2:
            problems.append(f"changed outside src/: {name}")
        elif name in current:
            if not name.endswith(SOURCE_SUFFIXES) or "node_modules" in (p.lower() for p in parts):
                problems.append(f"not a source file: {name}")
            elif len(current[name]) > MAX_SOURCE_BYTES:
                problems.append(f"file too large: {name}")
    return problems


class Unparseable(Exception):
    """The changed source cannot be parsed, so it cannot be checked and must not be run."""


def original_imports(original: dict[str, bytes], scan: dict) -> tuple[str, ...]:
    """Packages src/ may import: React, plus whatever the task itself already uses."""
    used = {s for name in _sources(original) for s in scan.get(name, {}).get("imports", ())
            if not s.startswith(("./", "../"))}
    return tuple(sorted(used | set(sandbox.RUNTIME_IMPORTS)))


def suspicious(original: dict[str, bytes], current: dict[str, bytes]) -> tuple[list[str], tuple[str, ...]]:
    """(constructs the change ADDED that could subvert the tests, packages src may import).

    Counts are compared over all of src/, so moving code between files is fine and
    anything the original already did is not held against a solution.
    """
    before, after = _sources(original), _sources(current)
    scan = sandbox.scan_sources(
        {**{f"before/{k}": v for k, v in before.items()}, **{f"after/{k}": v for k, v in after.items()}}
    )
    broken = sorted(k for k, v in scan.items() if "error" in v)
    if any(k.startswith("before/") for k in broken):
        raise sandbox.SandboxError(f"the task's own source cannot be parsed: {broken}")
    if broken:
        raise Unparseable([f"{k[6:]}: {scan[k]['error']}" for k in broken])
    allowed = original_imports(original, {k[7:]: v for k, v in scan.items() if k.startswith("before/")})
    old: Counter[str] = Counter()
    new: Counter[str] = Counter()
    problems = []
    for name in before:
        old.update(scan[f"before/{name}"]["found"])
    for name in after:
        result = scan[f"after/{name}"]
        new.update(result["found"])
        for spec in result["imports"]:
            if spec.startswith(("./", "../")):
                depth = name.count("/")  # folders between the workspace root and this file
                for part in spec.split("/"):
                    depth += -1 if part == ".." else 0 if part in (".", "") else 1
                    if depth < 1:
                        problems.append(f"import leaves src/ in {name}")
                        break
            elif spec not in allowed:
                problems.append(f"import of {spec!r} in {name}")
    problems += sorted(f"added {what}" for what in (new - old))
    return problems, allowed


def build_and_test(
    data: TaskData, source: dict[str, bytes], src_imports: tuple[str, ...]
) -> tuple[sandbox.Compiled, sandbox.TestRun, sandbox.TestRun]:
    """A fresh copy of the ORIGINAL task, with `source` as its whole src/, plus hidden tests."""
    run_dir = sandbox.new_run_dir()
    try:
        project = run_dir / "project"
        files = {k: v for k, v in data.project.items() if not k.startswith("src/")}
        files |= {k: v for k, v in source.items() if k.startswith("src/") and k.endswith(SOURCE_SUFFIXES)}
        files |= {f"tests/hidden/{k}": v for k, v in data.hidden.items()}
        write_tree(project, files)
        compiled = sandbox.compile_project(project, run_dir / "build")
        visible = sandbox.run_tests(compiled.build, sandbox.test_outputs(project), src_imports)
        hidden = sandbox.run_tests(compiled.build, sandbox.test_outputs(project, "tests/hidden"), src_imports)
        return compiled, visible, hidden
    finally:
        sandbox.remove_run_dir(run_dir)


def verdict(data: TaskData, compiled: sandbox.Compiled, visible: sandbox.TestRun,
            hidden: sandbox.TestRun) -> GradeResult:
    visible_ok = visible.ok and visible.passed == data.visible_tests
    hidden_ok = hidden.ok and hidden.passed == data.hidden_tests
    details = {
        "typecheck": compiled.ok,
        "visible": f"{visible.passed}/{data.visible_tests}",
        "hidden": f"{hidden.passed}/{data.hidden_tests}",
        "timed_out": visible.timed_out or hidden.timed_out or compiled.timed_out,
    }
    if not compiled.ok:
        details["output"] = compiled.output[:MAX_DETAIL]
        return GradeResult(False, error_type=ErrorType.TYPE_ERROR, details=details)
    if not (visible_ok and hidden_ok):
        details["output"] = (visible.output if not visible_ok else hidden.output)[-MAX_DETAIL:]
        # All tests pass but there are more of them than declared: a person should look.
        odd = (visible.ok and visible.passed > data.visible_tests) or (hidden.ok and hidden.passed > data.hidden_tests)
        return GradeResult(False, error_type=ErrorType.TESTS_FAILED, review_flag=odd, details=details)
    return GradeResult(True, details=details)


def grade_workspace(data: TaskData, workspace: Path) -> GradeResult:
    if not workspace.is_dir():
        return GradeResult(False, error_type=ErrorType.TAMPERED, details={"problems": ["workspace is gone"]})
    current, links = read_tree(workspace)
    problems = tampering(data.project, current, links)
    if problems:
        return GradeResult(False, error_type=ErrorType.TAMPERED, details={"problems": problems[:20]})
    if current == data.project:
        return GradeResult(False, error_type=ErrorType.NO_CHANGE)
    try:
        problems, allowed = suspicious(data.project, current)
    except Unparseable as exc:
        return GradeResult(False, error_type=ErrorType.TYPE_ERROR, details={"problems": exc.args[0][:20]})
    if problems:
        return GradeResult(False, error_type=ErrorType.TAMPERED, details={"problems": problems[:20]})
    return verdict(data, *build_and_test(data, current, allowed))

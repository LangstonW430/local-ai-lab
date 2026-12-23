"""Proves each task is usable: the bug is caught, the reference fix passes."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from lab.grading.bugfix import (
    Unparseable, build_and_test, original_imports, suspicious, tampering, verdict)
from lab.tasks.bugfix import loader
from lab.tools import sandbox

# split -> (easy, medium, hard)
BALANCE = {"tune": (3, 4, 3), "check": (2, 2, 1), "locked": (5, 5, 5)}
TSCONFIG = {
    "compilerOptions": {
        "target": "ES2022", "module": "NodeNext", "moduleResolution": "NodeNext", "jsx": "react-jsx",
        "strict": True, "rootDir": ".", "skipLibCheck": True, "types": ["node"],
    },
    "include": ["src", "tests"],
}
PACKAGE = {"private": True, "type": "module"}


@dataclass
class Report:
    id: str
    problems: list[tuple[str, str]] = field(default_factory=list)  # (kind, explanation)

    @property
    def ok(self) -> bool:
        return not self.problems

    def add(self, kind: str, text: str) -> None:
        self.problems.append((kind, text))


def check_structure(data: loader.TaskData) -> list[str]:
    problems = []
    project = data.project
    if not 5 <= len(project) <= 20:
        problems.append(f"project/ has {len(project)} files; 5 to 20 are allowed")
    for name, expected in (("package.json", PACKAGE), ("tsconfig.json", TSCONFIG)):
        try:
            matches = json.loads(project.get(name, b"")) == expected
        except ValueError:
            matches = False
        if not matches:
            problems.append(f"project/{name} is not the required file")
    for name in project:
        top = name.split("/")[0]
        if name not in ("package.json", "tsconfig.json") and top not in ("src", "tests"):
            problems.append("project/ holds files outside src/ and tests/")
        elif top == "src" and not name.endswith((".ts", ".tsx")):
            problems.append("project/src/ holds a file that is not .ts or .tsx")
        elif top == "tests" and not re.fullmatch(r"tests/(setup\.ts|[^/]+\.test\.tsx?)", name):
            problems.append("project/tests/ may only hold setup.ts and *.test.ts(x)")
    if "tests/setup.ts" not in project:
        problems.append("project/tests/setup.ts is missing")
    if not any(re.fullmatch(r"tests/[^/]+\.test\.tsx?", n) for n in project):
        problems.append("project/tests/ has no test file")
    if not data.hidden or not all(re.fullmatch(r"[^/]+\.test\.tsx?", n) for n in data.hidden):
        problems.append("hidden/ must hold only *.test.ts(x) files")
    if any(body in project.values() for body in data.hidden.values()):
        problems.append("a hidden test is also visible in project/")
    if not data.reference or not all(n.startswith("src/") and n.endswith((".ts", ".tsx")) for n in data.reference):
        problems.append("reference/ may only hold .ts or .tsx files under reference/src/")
    elif all(project.get(k) == v for k, v in data.reference.items()):
        problems.append("reference/ changes nothing")
    if not data.report.strip():
        problems.append("report.md is empty")
    return sorted(set(problems))


def validate_task(directory: Path, split: str, repeat: int = 2) -> Report:
    report = Report(directory.name)
    try:
        data = loader.load_task(directory, split)
    except loader.TaskError as exc:
        report.add("unreadable", str(exc))
        return report
    for problem in check_structure(data):
        report.add("structure", problem)
    if not report.ok:
        return report

    fixed = {**data.project, **data.reference}
    # The reference must be acceptable under the very rules solutions are held to.
    changes = tampering(data.project, fixed, [])
    try:
        flagged, allowed = suspicious(data.project, fixed)
    except Unparseable as exc:
        report.add("reference breaks the rules", str(exc.args[0]))
        return report
    for problem in changes + flagged:
        report.add("reference breaks the rules", problem)
    imports = original_imports(data.project, sandbox.scan_sources(
        {k: v.decode("utf-8", "replace") for k, v in data.project.items() if k.startswith("src/")}
    ))

    outcomes: set[tuple] = set()
    for _ in range(max(1, repeat)):
        compiled, visible, hidden = build_and_test(data, data.project, imports)
        caught = not compiled.ok or hidden.failed > 0 or bool(hidden.crashed)
        if not caught:
            report.add("bug not caught", "the buggy version passes the type check and every hidden test")
        buggy = (compiled.ok, visible.passed, visible.failed, hidden.passed, hidden.failed)

        compiled, visible, hidden = build_and_test(data, fixed, allowed)
        result = verdict(data, compiled, visible, hidden)
        if not result.passed:
            note = (f"reference does not pass: typecheck={compiled.ok}, visible {result.details['visible']} "
                    f"(failed {visible.failed}), hidden {result.details['hidden']} (failed {hidden.failed})\n"
                    f"{result.details.get('output', '')[-1500:]}")
            report.add("reference fails", note)
        outcomes.add((buggy, result.passed, visible.passed, hidden.passed))
        if report.problems:
            break
    if len(outcomes) > 1:
        report.add("flaky", "results differ between runs")
    return report


def check_set(split: str, reports: list[Report], directories: list[Path]) -> list[str]:
    """Split-wide rules: how many tasks, their ids and difficulty balance."""
    problems = []
    easy, medium, hard = BALANCE[split]
    total = easy + medium + hard
    expected = [f"{loader.ID_PREFIX[split]}{n:02d}" for n in range(1, total + 1)]
    names = [d.name for d in directories]
    if names != expected:
        problems.append(f"expected tasks {expected[0]}..{expected[-1]} ({total}), found {len(names)}")
    seen: Counter[str] = Counter()
    for directory in directories:
        try:
            seen[loader.load_task(directory, split).difficulty] += 1
        except loader.TaskError:
            pass
    got = (seen["easy"], seen["medium"], seen["hard"])
    if got != (easy, medium, hard):
        problems.append(f"difficulty balance (easy, medium, hard) is {got}, should be {(easy, medium, hard)}")
    return problems

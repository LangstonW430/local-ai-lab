"""`python -m lab bugfix setup|validate`."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from collections import Counter

from lab.core.access import require_access, shows_task_detail
from lab.core.types import SPLITS
from lab.tasks.bugfix import loader, validate
from lab.tools import sandbox


def setup(args: argparse.Namespace) -> int:
    npm = shutil.which("npm")
    if not npm:
        print("error: npm is not on PATH")
        return 2
    done = subprocess.run([npm, "ci", "--ignore-scripts"], cwd=sandbox.toolchain_dir())
    if done.returncode == 0:
        print("toolchain installed")
    return done.returncode


def _validate_split(split: str, task: str | None, repeat: int) -> bool:
    directories = loader.task_dirs(split)
    everything = directories
    if task:
        directories = [d for d in directories if d.name == task]
        if not directories:
            print(f"{split}: no task with that id")
            return False
    reports = []
    for directory in directories:
        report = validate.validate_task(directory, split, repeat)
        reports.append(report)
        if split == "locked":
            print(f"  {report.id}: {'pass' if report.ok else 'FAIL'}", flush=True)
        elif shows_task_detail(split):
            print(f"  {report.id}: {'pass' if report.ok else 'FAIL'}", flush=True)
            for _, text in report.problems:
                print("      " + text.replace("\n", "\n      "))
    set_problems = [] if task else validate.check_set(split, reports, everything)
    passed = sum(r.ok for r in reports)
    print(f"{split}: {passed}/{len(reports)} tasks pass")
    if split == "check":
        kinds = Counter(kind for r in reports for kind in {k for k, _ in r.problems})
        for kind, count in sorted(kinds.items()):
            print(f"  {count} task(s): {kind}")
    for problem in set_problems:
        # Counts and balance only; nothing about any particular task.
        print(f"  {split}: {problem}")
    return passed == len(reports) and not set_problems and bool(reports)


def run_validate(args: argparse.Namespace) -> int:
    if args.split:
        splits = [args.split]
    elif args.task:
        splits = [s for s, prefix in loader.ID_PREFIX.items() if args.task.startswith(prefix)]
        if not splits:
            raise ValueError("task ids look like t01, c01 or l01")
    else:
        splits = ["tune", "check"]
    for split in splits:
        require_access(split, allow_locked=args.allow_locked, action="bugfix validate", note=args.task or "all")
    sandbox.toolchain_modules()
    results = [_validate_split(split, args.task, args.repeat) for split in splits]
    return 0 if all(results) else 1


def _guarded(func):
    def run(args: argparse.Namespace) -> int:
        try:
            return func(args)
        except sandbox.SandboxError as exc:
            print(f"error: {exc}")
            return 2

    return run


def register_cli(subparsers) -> None:
    group = subparsers.add_parser("bugfix", help="benchmark C: bug-fixing tasks")
    commands = group.add_subparsers(dest="bugfix_command", required=True)
    commands.add_parser("setup", help="install the Node toolchain (npm ci --ignore-scripts)").set_defaults(
        func=_guarded(setup)
    )
    check = commands.add_parser("validate", help="prove each task catches its bug and its fix passes")
    check.add_argument("--split", choices=SPLITS, help="default: tune and check")
    check.add_argument("--task", help="one task id, such as t01")
    check.add_argument("--repeat", type=int, default=2, help="runs per task, to catch flaky tests (default 2)")
    check.add_argument("--allow-locked", action="store_true")
    check.set_defaults(func=_guarded(run_validate))

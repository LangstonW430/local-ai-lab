"""`python -m lab ...`. Each area adds its own subcommands in a register_cli() function."""

from __future__ import annotations

import argparse
import importlib
import sys

# Modules that may define register_cli(subparsers). Missing ones are skipped.
COMMAND_MODULES = (
    "lab.runner.cli",
    "lab.tasks.internships.cli",
    "lab.tasks.study.cli",
    "lab.tasks.bugfix.cli",
    "lab.reports.cli",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lab", description="Local LLM benchmark lab (experimental).")
    subparsers = parser.add_subparsers(dest="command", metavar="command")
    for name in COMMAND_MODULES:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name and name.startswith(exc.name):
                continue
            raise
        module.register_cli(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # untrusted text must not crash the console
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    try:
        return args.func(args) or 0
    except (PermissionError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130

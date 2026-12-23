"""`lab report`, `lab compare` and `lab power`."""

from __future__ import annotations

import argparse

from lab.reports import power
from lab.reports.compare import compare
from lab.reports.data import load_batch, printable
from lab.reports.report import render
from lab.storage import Store


def _report(args: argparse.Namespace) -> int:
    with Store() as store:
        if not args.batch:
            batches = store.list_batches()
            for b in batches:
                print(f"{printable(b['id'])}  {b['bench']}/{b['split']}  done {b['done']}, "
                      f"infra errors {b['infra_error']}, unfinished {b['running']}")
            if not batches:
                print("no batches yet")
            return 0
        print(render(load_batch(store, args.batch, allow_locked=args.allow_locked)))
    return 0


def _compare(args: argparse.Namespace) -> int:
    with Store() as store:
        print(compare(store, args.sides, noise_specs=args.noise, allow_locked=args.allow_locked,
                      force=args.force))
    return 0


def register_cli(subparsers) -> None:
    report = subparsers.add_parser("report", help="results of a batch (without --batch: list batches)")
    report.add_argument("--batch")
    report.add_argument("--allow-locked", action="store_true", help="read a locked batch (logged)")
    report.set_defaults(func=_report)

    compare_parser = subparsers.add_parser("compare", help="compare harnesses on the same tasks and setup")
    compare_parser.add_argument("sides", nargs="+", metavar="BATCH[:HARNESS]", help="the first is the baseline")
    compare_parser.add_argument("--noise", nargs=2, metavar="BATCH[:HARNESS]",
                                help="the A/A pair to use (default: found automatically)")
    compare_parser.add_argument("--force", action="store_true", help="compare despite setup mismatches")
    compare_parser.add_argument("--allow-locked", action="store_true", help="read locked batches (logged)")
    compare_parser.set_defaults(func=_compare)
    power.register_cli(subparsers)

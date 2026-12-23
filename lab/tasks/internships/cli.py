"""`python -m lab internships ...`"""

from __future__ import annotations

import argparse

from lab.tasks.internships import collector, review, simplify, split, store
from lab.tasks.internships.labeler import Labeler, default_keys, enable_ansi


def _collect(args: argparse.Namespace) -> int:
    report = collector.collect(target=args.target, per_company=args.per_company, log=print)
    print(collector.format_report(report))
    return 0


def _simplify(args: argparse.Namespace) -> int:
    result = simplify.add(args.add, per_company=args.per_company, log=print)
    print(f"added {result['added']} postings from {result['companies']} companies "
          f"(at most {result['most_per_company']} each): {result['software_data_ai']} software, "
          f"data or AI/ML, {result['other']} other")
    for heading, key in (("by source", "by_source"), ("roles skipped", "skipped")):
        print(f"{heading}: " + (", ".join(f"{n} {v}" for n, v in sorted(result[key].items())) or "none"))
    print(collector.format_report(collector.stored_report()))
    return 0


def _stats(args: argparse.Namespace) -> int:
    print(collector.format_report(collector.stored_report()))
    return 0


def _label(args: argparse.Namespace) -> int:
    if args.relabel:
        items = review.relabel_items(args.count, allow_locked=args.allow_locked)
    elif args.allow_locked:
        raise ValueError("--allow-locked only applies to --relabel")
    else:
        items = review.label_items()
    if not items:
        print("Label some postings before relabeling." if args.relabel else
              "Nothing to label: run `internships collect`, or every posting is already in the split.")
        return 1
    enable_ansi()
    Labeler(items, keys=default_keys(), relabel=args.relabel).run()
    return 0


def _split(args: argparse.Namespace) -> int:
    if args.force:
        print("WARNING: redoing the split makes earlier benchmark A results incomparable.")
    counts = split.make_split(force=args.force, allow_locked=args.allow_locked)
    print(", ".join(f"{name}: {n}" for name, n in counts.items()))
    if counts["unused"]:
        print(f"{counts['unused']} labeled postings beyond {split.TOTAL} belong to no split.")
    print(f"Back up {store.locked_root()} now; it is not in git.")
    return 0


def _agreement(args: argparse.Namespace) -> int:
    result = review.agreement(allow_locked=args.allow_locked)
    print(f"postings labeled twice: {result['compared']}")
    for name, value in result["fields"].items():
        kappa = "n/a" if value["kappa"] is None else f"{value['kappa']:.2f}"
        print(f"  {name:9s} agreement {value['agree']:.0%}   Cohen's kappa {kappa}")
    return 0


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    group = subparsers.add_parser("internships", help="benchmark A: judging internship postings")
    group.set_defaults(func=lambda args: group.print_help() or 1)
    commands = group.add_subparsers(dest="internships_command", metavar="command")

    collect = commands.add_parser("collect", help="fetch public postings (only ever adds)")
    collect.add_argument("--target", type=int, default=150, help="total postings to hold")
    collect.add_argument("--per-company", type=int, default=8)
    collect.set_defaults(func=_collect)

    listed = commands.add_parser("simplify", help="add postings for roles in the Summer 2027 list")
    listed.add_argument("--add", type=int, default=50, help="how many new postings")
    listed.add_argument("--per-company", type=int, default=2, help="most new postings per company")
    listed.set_defaults(func=_simplify)

    commands.add_parser("stats", help="counts by source and hard-case type").set_defaults(func=_stats)

    label = commands.add_parser("label", help="label postings in the terminal")
    label.add_argument("--relabel", action="store_true", help="blind second pass for self-agreement")
    label.add_argument("--count", type=int, default=30, help="size of the relabel sample")
    label.add_argument("--allow-locked", action="store_true")
    label.set_defaults(func=_label)

    make = commands.add_parser("split", help="freeze 60 tune / 20 check / 70 locked")
    make.add_argument("--force", action="store_true")
    make.add_argument("--allow-locked", action="store_true")
    make.set_defaults(func=_split)

    agree = commands.add_parser("agreement", help="self-agreement per field")
    agree.add_argument("--allow-locked", action="store_true")
    agree.set_defaults(func=_agreement)

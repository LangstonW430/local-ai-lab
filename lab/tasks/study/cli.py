"""`python -m lab study ...`"""

from __future__ import annotations

import argparse
from pathlib import Path

from lab.core.access import require_access
from lab.tasks.study import authoring, documents, review, split, store


def _import(args: argparse.Namespace) -> int:
    failed = 0
    files = documents.expand(args.paths)
    if store.is_split():
        print("note: new documents change every task's fingerprint; unfinished batches cannot resume")
    for path in files:
        try:
            result = documents.import_file(path)
        except (ValueError, OSError) as exc:
            print(f"FAILED {store.one_line(path.name)}: {store.one_line(exc)}")
            failed += 1
            continue
        print(f"{result.status}: {result.name} ({result.pages} pages)")
        for warning in result.warnings:
            print(f"  warning: {store.one_line(warning)}")
    if not files:
        print("no .pdf, .md or .txt files found")
    return 1 if failed else 0


def _documents(args: argparse.Namespace) -> None:
    for name, sha in sorted(documents.library().items()):
        print(f"{sha[:12]}  {len(documents.load_document(sha)['pages']):4} pages  {name}")


def _remove(args: argparse.Namespace) -> None:
    documents.remove(args.name)
    print("removed")


def _add(args: argparse.Namespace) -> None:
    added = authoring.write_questions(input, print, args.document, args.page)
    print(f"added {added}")
    if added and store.is_split():
        print("note: the split is frozen, so new questions are not used")


def _import_drafts(args: argparse.Namespace) -> None:
    added = authoring.import_drafts(Path(args.file), print)
    print(f"added {added} drafts; approve them with: python -m lab study questions review")


def _review_drafts(args: argparse.Namespace) -> None:
    print(authoring.review_drafts(input, print))


def _locked_flag(args: argparse.Namespace, action: str) -> bool:
    if args.allow_locked:
        require_access("locked", allow_locked=True, action=action)
    return args.allow_locked


def _list(args: argparse.Namespace) -> None:
    locked = _locked_flag(args, "study questions list")
    for q in store.load_questions(locked):
        if args.status in (None, q["status"]):
            print(
                f"{q['id']}  {q['status']:8} {q.get('split') or '-':6} p{store.one_line(q.get('page'))} "
                f"{store.one_line(q['question'])[:80]}"
            )


def _edit(args: argparse.Namespace) -> int:
    locked = _locked_flag(args, "study questions edit")
    questions = store.load_questions(locked)
    for index, question in enumerate(questions):
        if question["id"] != args.id:
            continue
        authoring.show_question(question, print)
        choice = input("e edit, r reject, a approve, q leave as is: ").strip().lower()
        if choice == "e":
            edited = authoring.edit_question(question, input, print)
            if not edited:
                return 1
            questions[index] = edited
        elif choice == "r":
            question["status"] = "rejected"
        elif choice == "a":
            wrong = authoring.problems(question)
            if wrong:
                print("cannot approve: " + "; ".join(wrong))
                return 1
            question["status"] = "approved"
            question["doc_sha"] = documents.library()[question["document"]]
        else:
            return 0
        store.save_questions(questions, locked)
        print("saved")
        return 0
    raise ValueError(f"no question {args.id!r} here (locked ones need --allow-locked)")


def _split(args: argparse.Namespace) -> None:
    counts = split.freeze(allow_locked=args.allow_locked, allow_fewer=args.allow_fewer)
    print("split frozen: " + ", ".join(f"{n} {s}" for s, n in counts.items()))
    print(f"locked questions are now in {store.questions_path(locked=True)}")
    print("Back up the locked/ folder, and delete any draft JSON files you imported.")


def _review(args: argparse.Namespace) -> None:
    ruled = review.review_batch(args.batch, input, print, allow_locked=args.allow_locked)
    print(f"{ruled} rulings saved")


def register_cli(subparsers) -> None:
    study = subparsers.add_parser("study", help="study-question benchmark: documents and questions")
    study.set_defaults(func=lambda args: study.print_help() or 1)
    commands = study.add_subparsers(metavar="subcommand")

    def command(parent, name: str, func, text: str) -> argparse.ArgumentParser:
        parser = parent.add_parser(name, help=text)
        parser.set_defaults(func=func)
        return parser

    command(commands, "import", _import, "import PDFs, .md and .txt notes").add_argument(
        "paths", nargs="+", metavar="PATH"
    )
    command(commands, "documents", _documents, "list imported documents")
    command(commands, "remove", _remove, "forget an unused document").add_argument("name")

    questions = commands.add_parser("questions", help="write and approve questions")
    questions.set_defaults(func=lambda args: questions.print_help() or 1)
    actions = questions.add_subparsers(metavar="action")
    add = command(actions, "add", _add, "write questions while reading a page")
    add.add_argument("--document")
    add.add_argument("--page", type=int, default=1)
    command(actions, "import", _import_drafts, "import draft questions from JSON").add_argument("file")
    command(actions, "review", _review_drafts, "approve, edit or reject drafts")
    listing = command(actions, "list", _list, "list questions")
    listing.add_argument("--status", choices=("draft", "approved", "rejected"))
    listing.add_argument("--allow-locked", action="store_true")
    edit = command(actions, "edit", _edit, "edit, approve or reject one question")
    edit.add_argument("id")
    edit.add_argument("--allow-locked", action="store_true")

    freeze = command(commands, "split", _split, "freeze the 24/12/24 split (once)")
    freeze.add_argument("--allow-locked", action="store_true", help="required: writes locked/study/")
    freeze.add_argument("--allow-fewer", action="store_true", help="split fewer than 60, same ratios")

    rule = command(commands, "review", _review, "rule on flagged answers from a batch")
    rule.add_argument("--batch", required=True)
    rule.add_argument("--allow-locked", action="store_true")

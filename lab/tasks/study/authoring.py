"""Writing and approving questions in the terminal.

`ask` and `out` are injected so tests can drive the tool. Everything shown that came from
a document or a file goes through store.clean first.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any, Callable

from lab.grading.study import ANSWER_TYPES, normalize, numbers_in
from lab.tasks.study import documents, store

Ask = Callable[[str], str]
Out = Callable[[str], None]


class Quit(Exception):
    pass


def _prompt(ask: Ask, text: str) -> str:
    try:
        return ask(text).strip()
    except EOFError:
        raise Quit() from None


def guess_type(answer: str) -> str:
    if normalize(answer) in ("yes", "no"):
        return "yesno"
    found = numbers_in(answer)
    if len(found) == 1 and len(normalize(answer).split()) <= 2 and answer.strip()[:1] in "-+.0123456789":
        return "number"
    return "text"


def problems(question: dict[str, Any]) -> list[str]:
    """Why this question cannot be approved. Empty when it can."""
    found = []
    for key in ("question", "answer", "document"):
        if not isinstance(question.get(key), str) or not question[key].strip():
            found.append(f"{key} is missing")
    variants = question.get("variants", [])
    if not isinstance(variants, list) or not all(isinstance(v, str) for v in variants):
        found.append("variants must be a list of strings")
    if question.get("type") not in ANSWER_TYPES:
        found.append(f"type must be one of {', '.join(ANSWER_TYPES)}")
    tolerance = question.get("tolerance")
    if tolerance is not None and not (isinstance(tolerance, (int, float)) and tolerance >= 0):
        found.append("tolerance must be a number, 0 or more")
    if found:
        return found
    if not normalize(question["answer"]):
        found.append("the answer has nothing to compare after normalization")
    if question["type"] == "yesno" and normalize(question["answer"]) not in ("yes", "no"):
        found.append("a yesno answer must be yes or no")
    if question["type"] == "number" and len(numbers_in(question["answer"])) != 1:
        found.append("a number answer must contain exactly one number")
    names = documents.library()
    if question["document"] not in names:
        found.append(f"no imported document named {store.one_line(question['document'])!r}")
    else:
        pages = documents.load_document(names[question["document"]])["pages"]
        page = question.get("page")
        if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= len(pages):
            found.append(f"page must be between 1 and {len(pages)}")
    return found


def new_id(taken: set[str]) -> str:
    while True:
        candidate = "q-" + secrets.token_hex(4)
        if candidate not in taken:
            return candidate


def _page_text(sha256: str, page: int) -> str:
    pages = documents.load_document(sha256)["pages"]
    if not 1 <= page <= len(pages):
        return "(no such page)"
    return store.clean(pages[page - 1]) or "(no extractable text on this page)"


def _show_page(out: Out, name: str, sha256: str, page: int) -> None:
    count = len(documents.load_document(sha256)["pages"])
    out(f"\n----- {name} - page {page}/{count} -----")
    out(_page_text(sha256, page))
    out("-----")


def _variants(text: str) -> list[str]:
    return [v.strip() for v in text.split(";") if v.strip()]


def _pick_document(ask: Ask, out: Out, names: list[str]) -> str:
    for number, name in enumerate(names, 1):
        out(f"  {number}. {name}")
    while True:
        choice = _prompt(ask, "document number (q quits): ")
        if choice == "q":
            raise Quit()
        if choice.isdigit() and 1 <= int(choice) <= len(names):
            return names[int(choice) - 1]


def write_questions(ask: Ask, out: Out, document: str | None = None, page: int = 1) -> int:
    """The owner writes questions against a shown page. They are saved as approved."""
    library = documents.library()
    if not library:
        raise ValueError("no documents yet: python -m lab study import PATH")
    if document is not None and document not in library:
        raise ValueError(f"no document named {document!r}")
    added = 0
    try:
        name = document or _pick_document(ask, out, sorted(library))
        shown = None
        while True:
            sha = library[name]
            count = len(documents.load_document(sha)["pages"])
            page = min(max(page, 1), count)
            if shown != (name, page):
                _show_page(out, name, sha, page)
                shown = (name, page)
            text = _prompt(ask, "question (n/p page, g N goto, d document, q quit): ")
            if text == "q":
                break
            if text in ("n", "p", ""):
                page += -1 if text == "p" else 1 if text == "n" else 0
            elif text.startswith("g ") and text[2:].strip().isdigit():
                page = int(text[2:])
            elif text == "d":
                name, page = _pick_document(ask, out, sorted(library)), 1
            else:
                answer = _prompt(ask, "answer (empty cancels): ")
                if not answer:
                    continue
                guess = guess_type(answer)
                kind = _prompt(ask, f"type {'/'.join(ANSWER_TYPES)} [{guess}]: ") or guess
                entry = {
                    "question": text,
                    "answer": answer,
                    "variants": _variants(_prompt(ask, "also accept (separate with ;): ")),
                    "type": kind,
                    "document": name,
                    "page": page,
                }
                wrong = problems(entry)
                if wrong:
                    out("not saved: " + "; ".join(wrong))
                    continue
                questions = store.load_questions()
                entry.update(
                    id=new_id({q["id"] for q in questions}), status="approved", doc_sha=sha, split=None
                )
                store.save_questions([*questions, entry])
                added += 1
                total = sum(q["status"] == "approved" for q in questions) + 1
                out(f"saved {entry['id']} ({total} approved in data/)")
    except Quit:
        pass
    return added


def import_drafts(path: Path, out: Out) -> int:
    """A JSON list from the owner. Everything arrives as a draft to be approved."""
    data = store.read_json(path, None) if path.is_file() else None
    if isinstance(data, dict):
        data = data.get("questions")
    if not isinstance(data, list):
        raise ValueError("expected a JSON list of question objects")
    questions = store.load_questions()
    seen = {q["question"] for q in questions}
    taken = {q["id"] for q in questions}
    library = documents.library()
    added = 0
    for number, item in enumerate(data, 1):
        if not isinstance(item, dict) or not isinstance(item.get("question"), str):
            out(f"item {number}: skipped, not a question object")
            continue
        if item["question"] in seen:
            out(f"item {number}: skipped, that question is already there")
            continue
        answer = item.get("answer")
        if isinstance(answer, bool):
            answer = "yes" if answer else "no"
        answer = "" if answer is None else str(answer)
        entry = {
            "question": item["question"],
            "answer": answer,
            "variants": item.get("variants", []),
            "type": item.get("type") or guess_type(answer),
            "document": item.get("document", ""),
            "page": item.get("page"),
        }
        if item.get("tolerance") is not None:
            entry["tolerance"] = item["tolerance"]
        wrong = problems(entry)
        if wrong:
            out(f"item {number}: imported, needs an edit: {'; '.join(wrong)}")
        entry.update(id=new_id(taken), status="draft", split=None)
        entry["doc_sha"] = library.get(entry["document"]) if isinstance(entry["document"], str) else None
        taken.add(entry["id"])
        seen.add(entry["question"])
        questions.append(entry)
        added += 1
    store.save_questions(questions)
    return added


def edit_question(question: dict[str, Any], ask: Ask, out: Out) -> dict[str, Any] | None:
    """An edited copy, or None if the result is not valid. Empty input keeps a value."""
    edited = dict(question)
    for key in ("question", "answer", "type", "document"):
        value = _prompt(ask, f"{key} [{store.one_line(question.get(key, ''))}]: ")
        if value:
            edited[key] = value
    current = question.get("variants") or []
    shown = store.one_line("; ".join(map(str, current)) if isinstance(current, list) else current)
    value = _prompt(ask, f"also accept [{shown}] (- clears): ")
    if value:
        edited["variants"] = [] if value == "-" else _variants(value)
    value = _prompt(ask, f"page [{store.one_line(question.get('page'))}]: ")
    if value.isdigit():
        edited["page"] = int(value)
    wrong = problems(edited)
    if wrong:
        out("not changed: " + "; ".join(wrong))
        return None
    edited["doc_sha"] = documents.library()[edited["document"]]
    return edited


def show_question(question: dict[str, Any], out: Out) -> None:
    out(f"\n{question['id']}  [{question['status']}]")
    for key in ("question", "answer", "variants", "type", "document", "page"):
        out(f"  {key}: {store.one_line(question.get(key))}")


def review_drafts(ask: Ask, out: Out) -> dict[str, int]:
    """Approve, edit or reject each draft, with its source page on screen."""
    counts = {"approved": 0, "rejected": 0}
    questions = store.load_questions()
    drafts = [i for i, q in enumerate(questions) if q["status"] == "draft"]
    try:
        for position, index in enumerate(drafts, 1):
            while True:
                question = questions[index]
                out(f"\n=== draft {position}/{len(drafts)} ===")
                page = question.get("page")
                if question.get("doc_sha") and isinstance(page, int):
                    _show_page(out, question["document"], question["doc_sha"], page)
                show_question(question, out)
                choice = _prompt(ask, "a approve, e edit, r reject, s skip, q quit: ").lower()
                if choice == "q":
                    raise Quit()
                if choice == "s":
                    break
                if choice == "e":
                    edited = edit_question(question, ask, out)
                    if edited:
                        questions[index] = edited
                        store.save_questions(questions)
                    continue
                if choice == "a":
                    wrong = problems(question)
                    if wrong:
                        out("cannot approve: " + "; ".join(wrong))
                        continue
                    question["doc_sha"] = documents.library()[question["document"]]
                if choice in ("a", "r"):
                    question["status"] = "approved" if choice == "a" else "rejected"
                    counts[question["status"]] += 1
                    store.save_questions(questions)
                    break
    except Quit:
        pass
    return counts

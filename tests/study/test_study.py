import json
import sqlite3

import pytest

from lab.core.access import LockedSplitError
from lab.core.config import db_path, locked_dir, repo_root
from lab.tasks.study import authoring, bench, documents, review, split, store


def tiny_pdf(texts):
    """A minimal PDF with one line of Helvetica per page; "" gives a page with no text."""
    count = len(texts)
    font = 3 + 2 * count
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(count))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {count} >>")
    for i, text in enumerate(texts):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>"
        )
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET" if text else ""
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    data, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{number} 0 obj\n{body}\nendobj\n".encode()
    start = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    data += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
    return data


def scripted(*lines):
    queue = list(lines)

    def ask(prompt):
        if not queue:
            raise EOFError
        return queue.pop(0)

    return ask


def notes(tmp_path, name="notes.md", pages=("alpha page one", "beta page two", "gamma page three")):
    path = tmp_path / name
    path.write_text("\f".join(pages), encoding="utf-8")
    return documents.import_file(path)


def test_pdf_page_numbers_and_scanned_warning(tmp_path):
    path = tmp_path / "scan me.pdf"
    path.write_bytes(tiny_pdf(["First page zebra", "", "Third page walrus"]))
    result = documents.import_file(path)
    pages = documents.load_document(result.sha256)["pages"]
    assert result.pages == 3 and "zebra" in pages[0] and pages[1] == "" and "walrus" in pages[2]
    assert "page(s) 2" in result.warnings[0]
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    with pytest.raises(ValueError):
        documents.import_file(broken)


def test_text_paging():
    assert documents.split_text("<!-- page -->\na\n<!-- page -->\nb\n") == ["a", "b"]
    assert documents.split_text("a\f\fc\f") == ["a", "", "c"]
    pages = documents.split_text(("x" * 100 + "\n") * 100 + "y" * 7000)
    assert len(pages) > 3 and max(map(len, pages)) <= documents.PAGE_CHARS


def test_changed_file_does_not_move_questions(tmp_path):
    first = notes(tmp_path)
    assert notes(tmp_path).status == "unchanged"
    second = notes(tmp_path, pages=("rewritten",))
    assert second.name == "notes (2).md" and second.warnings
    assert documents.library()["notes.md"] == first.sha256
    assert documents.load_document(first.sha256)["pages"][0] == "alpha page one"


def test_authoring_with_injected_input(tmp_path):
    notes(tmp_path)
    shown = []
    ask = scripted("1", "n", "Which greek letter is on page two?", "beta", "", "B; the beta",
                   "Bad number?", "a lot", "number", "", "q")
    assert authoring.write_questions(ask, shown.append) == 1
    [q] = store.load_questions()
    assert (q["page"], q["status"], q["type"], q["variants"]) == (2, "approved", "text", ["B", "the beta"])
    assert any("beta page two" in line for line in shown)
    assert any(line.startswith("not saved") for line in shown)


def test_drafts_review_and_terminal_safety(tmp_path):
    notes(tmp_path, pages=("evil \x1b]0;title\x07\x1b[31mred\u202e text",))
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps([
        {"question": "Colour?", "answer": "red", "document": "notes.md", "page": 1},
        {"question": "Broken?", "answer": "x", "document": "nope.md", "page": 9},
        {"question": "Third?", "answer": True, "document": "notes.md", "page": 1},
        "junk",
    ]), encoding="utf-8")
    shown = []
    assert authoring.import_drafts(drafts, shown.append) == 3
    counts = authoring.review_drafts(scripted("a", "a", "r", "e", "", "", "", "", "", "", "a"), shown.append)
    assert counts == {"approved": 2, "rejected": 1}
    text = "\n".join(shown)
    assert "\x1b" not in text and "\u202e" not in text and "title" not in text and "cannot approve" in text


def make_questions(tmp_path, count=60):
    a, b = notes(tmp_path), notes(tmp_path, "other.md", ("delta", "epsilon"))
    questions = []
    for i in range(count):
        name, sha = ("notes.md", a.sha256) if i < count * 2 // 3 else ("other.md", b.sha256)
        questions.append({"id": f"q-{i:04}", "status": "approved", "split": None, "question": f"Q number {i}?",
                          "answer": f"answer{i}", "variants": [], "type": "text", "document": name,
                          "doc_sha": sha, "page": 1})
    store.save_questions(questions)
    return questions


def test_split_is_balanced_frozen_and_moves_locked(tmp_path):
    questions = make_questions(tmp_path)
    assert split.assign(questions) == split.assign(list(reversed(questions)))
    with pytest.raises(LockedSplitError):
        split.freeze(allow_locked=False)
    assert split.freeze(allow_locked=True) == {"tune": 24, "check": 12, "locked": 24}
    unlocked, locked = store.load_questions(), store.load_questions(locked=True)
    assert len(unlocked) == 36 and len(locked) == 24
    assert not {q["question"] for q in unlocked} & {q["question"] for q in locked}
    for name, total in (("notes.md", 40), ("other.md", 20)):
        for s, target in split.TARGETS.items():
            got = sum(q["document"] == name and q["split"] == s for q in unlocked + locked)
            assert abs(got - total * target / 60) <= 1
    assert "study split" in (locked_dir() / "access.log").read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        split.freeze(allow_locked=True)


def test_too_few_needs_flag(tmp_path):
    make_questions(tmp_path, 10)
    with pytest.raises(ValueError):
        split.freeze(allow_locked=True)
    assert split.freeze(allow_locked=True, allow_fewer=True) == {"tune": 4, "check": 2, "locked": 4}


def test_sample_tasks_search_and_grading():
    study = bench.create()
    tasks = study.load_tasks("tune")
    assert [t.id for t in tasks] == [f"study-sample-0{i}" for i in range(1, 6)]
    assert study.load_tasks("check") == [] and study.load_tasks("locked") == []
    questions, _ = bench.load_sample()
    for task, question in zip(tasks, questions):
        assert not hasattr(task, "answer") and task.content == question["question"]
        with study.open_attempt(task) as attempt:
            corpus = attempt.resources["corpus"]
            assert len(corpus.pages()) == 5
            assert question["page"] in [p.page for p in corpus.search(task.content, 3)]
            answer = {k: question[k] for k in ("answer", "document", "page")}
            assert attempt.grade(json.dumps(answer)).passed
            assert authoring.guess_type(question["answer"]) == question["type"]
        assert 100 < study.estimate_prompt_tokens(task) < 4000


def test_owner_questions_replace_sample_and_never_mix(tmp_path):
    make_questions(tmp_path, 10)
    assert bench.create().load_tasks("tune") == []  # not split yet, and no sample either
    split.freeze(allow_locked=True, allow_fewer=True)
    tasks = bench.create().load_tasks("tune")
    assert len(tasks) == 4 and not any("sample" in t.id for t in tasks)
    before = tasks[0].fingerprint
    notes(tmp_path, "new.md", ("zeta",))
    assert bench.create().load_tasks("tune")[0].fingerprint != before


def fake_database(split_name, details):
    db_path().parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path())
    connection.executescript((repo_root() / "lab/core/schema.sql").read_text(encoding="utf-8"))
    connection.execute("INSERT INTO batches VALUES ('b', 'now', 'study', ?, '{}')", (split_name,))
    connection.execute(
        "INSERT INTO runs (batch_id, task_id, task_hash, bench, split, harness, harness_version, harness_hash, "
        "repeat, status, review_flag, client, settings_json, details_json, started_at) VALUES "
        "('b', 'study-sample-01', 'h', 'study', ?, 'x', '1', 'h', 0, 'done', 1, 'fake', '{}', ?, 'now')",
        (split_name, json.dumps(details)),
    )
    connection.commit()
    connection.close()


DETAILS = {"question_fp": "f" * 64, "normalized_answer": "newt thing", "given_answer": "a newt\x1b[2J thing"}


def test_review_saves_ruling_once():
    fake_database("tune", DETAILS)
    shown = []
    assert review.review_batch("b", scripted("r"), shown.append) == 1
    assert store.load_rulings() == {"f" * 64 + "\tnewt thing": True}
    assert "\x1b" not in "\n".join(shown)
    assert review.review_batch("b", scripted(), shown.append) == 0


@pytest.mark.parametrize("split_name", ["check", "locked"])
def test_review_respects_split_visibility(split_name):
    fake_database(split_name, DETAILS)
    shown = []
    if split_name == "locked":
        with pytest.raises(LockedSplitError):
            review.review_batch("b", scripted("r"), shown.append)
    else:
        assert review.review_batch("b", scripted("r"), shown.append) == 0
    assert "newt" not in "\n".join(shown)


def test_cli_is_wired(tmp_path, capsys):
    from lab.cli import main

    path = tmp_path / "n.txt"
    path.write_text("hello", encoding="utf-8")
    assert main(["study", "import", str(path)]) == 0
    assert main(["study", "documents"]) == 0 and "n.txt" in capsys.readouterr().out
    assert main(["study", "split"]) == 2
    assert main(["study"]) == 1

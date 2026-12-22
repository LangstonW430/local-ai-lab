"""Benchmark B as the runner sees it.

With no owner questions in data/study/, the committed sample (tune only, ids
"study-sample-NN") is used instead. The two are never mixed.
"""

from __future__ import annotations

import hashlib
import json
import sys
from contextlib import contextmanager
from typing import Any, Iterator

from lab.core.types import SPLITS, GradeResult, Task
from lab.grading import study as grading
from lab.tasks.study import documents, store
from lab.tasks.study.corpus import Corpus

INSTRUCTIONS = (
    "Answer the question using only the provided documents. Reply with one JSON object and "
    'nothing else: {"answer": "...", "document": "...", "page": 1}\n'
    '"answer": as short as possible (a name, phrase or number; "yes" or "no" for yes/no '
    "questions). Give one answer, not a list of options.\n"
    '"document": the name of the document that contains the answer, exactly as shown.\n'
    '"page": the page number in that document, counting from 1.'
)
PAGES_IN_PROMPT = 6


def load_sample() -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    raw = store.read_json(store.sample_dir() / "questions.json", [])
    names = sorted({q["document"] for q in raw})
    pages = {
        name: documents.split_text((store.sample_dir() / name).read_text(encoding="utf-8"))
        for name in names
    }
    return [{**q, "status": "approved", "split": "tune"} for q in raw], pages


def using_sample() -> bool:
    """True only while the owner has no questions at all."""
    return not store.is_split() and not store.load_questions()


class StudyAttempt:
    tools = None
    workspace = None

    def __init__(self, question: dict[str, Any], corpus: Corpus):
        self._question = question
        self.resources: dict[str, Any] = {"corpus": corpus}

    def grade(self, answer: str | None) -> GradeResult:
        locked = self._question.get("split") == "locked"
        return grading.grade(self._question, answer, store.load_rulings(locked))


class StudyBench:
    id = "study"

    def __init__(self) -> None:
        self._questions: dict[str, dict[str, Any]] = {}
        self._pages: dict[str, dict[str, list[str]]] = {}  # task id -> documents
        self._corpora: dict[int, Corpus] = {}

    def load_tasks(self, split: str) -> list[Task]:
        if split not in SPLITS:
            raise ValueError(f"unknown split {split!r}")
        if using_sample():
            if split != "tune":
                return []
            print("study: no questions in data/study; using the made-up SAMPLE set", file=sys.stderr)
            questions, pages = load_sample()
            prefix = "study-sample-"
        else:
            if not store.is_split():
                print("study: run `python -m lab study split` first", file=sys.stderr)
                return []
            # The runner has called require_access for the locked split before this.
            questions = store.load_questions(locked=split == "locked")
            pages = {
                name: documents.load_document(sha)["pages"]
                for name, sha in documents.library().items()
            }
            prefix = "study-"
        corpus_hash = hashlib.sha256(json.dumps(pages, sort_keys=True).encode()).hexdigest()
        tasks = []
        for question in questions:
            if question["status"] != "approved" or question.get("split") != split:
                continue
            task_id = prefix + question["id"]
            defining = [
                question["question"], question["answer"], question.get("variants", []),
                question["type"], question.get("tolerance"), question["document"],
                question.get("doc_sha"), question["page"], corpus_hash, INSTRUCTIONS,
            ]
            self._questions[task_id] = question
            self._pages[task_id] = pages
            tasks.append(
                Task(
                    id=task_id,
                    bench=self.id,
                    split=split,
                    instructions=INSTRUCTIONS,
                    content=question["question"],
                    fingerprint=hashlib.sha256(json.dumps(defining).encode()).hexdigest(),
                )
            )
        return sorted(tasks, key=lambda t: t.id)

    def _corpus(self, task_id: str) -> Corpus:
        pages = self._pages[task_id]
        if id(pages) not in self._corpora:
            self._corpora[id(pages)] = Corpus(pages)
        return self._corpora[id(pages)]

    @contextmanager
    def open_attempt(self, task: Task) -> Iterator[StudyAttempt]:
        if task.id not in self._questions:
            self.load_tasks(task.split)
        yield StudyAttempt(self._questions[task.id], self._corpus(task.id))

    def estimate_prompt_tokens(self, task: Task) -> int:
        """Instructions, question and the largest few pages, at ~3 characters a token."""
        if task.id not in self._pages:
            self.load_tasks(task.split)
        sizes = sorted((len(p.text) for p in self._corpus(task.id).pages()), reverse=True)
        return (len(task.instructions) + len(task.content) + sum(sizes[:PAGES_IN_PROMPT])) // 3 + 500


def create() -> StudyBench:
    return StudyBench()

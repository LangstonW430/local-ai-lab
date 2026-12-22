"""Importing PDFs and notes into pages.

A document is stored under the hash of the file's bytes, and a document NAME is bound to
one hash for good: a changed file imports under a new name, so questions never move.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from lab.tasks.study import store

SUFFIXES = (".pdf", ".md", ".txt")
PAGE_CHARS = 3000
_MARKER = re.compile(r"^[ \t]*<!--\s*page\s*-->[ \t]*$", re.M | re.I)


@dataclass
class ImportResult:
    name: str
    sha256: str
    pages: int
    status: str  # "imported" | "unchanged"
    warnings: list[str] = field(default_factory=list)


def split_text(text: str) -> list[str]:
    """Form feeds, else `<!-- page -->` lines, else ~3000 characters cut at line ends."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if "\f" in text:
        pages = text.split("\f")
    elif _MARKER.search(text):
        pages = _MARKER.split(text)
        if not pages[0].strip():
            pages = pages[1:]  # a marker on the first line starts page 1
    else:
        pages, current = [], ""
        for line in text.splitlines(keepends=True):
            while line:
                if current and len(current) + len(line) > PAGE_CHARS:
                    pages.append(current)
                    current = ""
                current, line = current + line[:PAGE_CHARS], line[PAGE_CHARS:]
        pages.append(current)
    pages = [page.strip() for page in pages]
    while pages and not pages[-1]:
        pages.pop()
    return pages


def extract_pdf(path: Path) -> list[str]:
    """One string per PDF page, in viewer order, so index + 1 is the page number."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("the PDF is password protected")
        pages = list(reader.pages)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"cannot read PDF ({type(exc).__name__})") from None
    texts = []
    for page in pages:
        try:
            text = page.extract_text() or ""
        except Exception:  # one broken page must not renumber or lose the others
            text = ""
        texts.append(text.encode("utf-8", "replace").decode("utf-8").strip())
    return texts


def library() -> dict[str, str]:
    """{document name: sha256} of everything imported."""
    return store.read_json(store.study_dir() / "library.json", {})


def load_document(sha256: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("bad document hash")
    path = store.study_dir() / "documents" / f"{sha256}.json"
    if not path.is_file():
        raise FileNotFoundError(f"document {sha256[:12]} is missing from data/study/documents")
    return store.read_json(path, {})


def safe_name(filename: str) -> str:
    name = "".join(c if c.isalnum() or c in " ._-()" else "_" for c in store.one_line(filename))
    return name[-100:].strip() or "document"


def _free_name(wanted: str, taken: dict[str, str]) -> str:
    lower = {name.casefold().rsplit(".", 1)[0] for name in taken}
    stem, dot, suffix = wanted.rpartition(".")
    stem = stem if dot else wanted
    candidate, number = wanted, 1
    # Compare without extensions: the grader accepts a citation without one.
    while candidate.casefold().rsplit(".", 1)[0] in lower:
        number += 1
        candidate = f"{stem} ({number}){dot}{suffix if dot else ''}"
    return candidate


def import_file(path: Path) -> ImportResult:
    suffix = path.suffix.lower()
    if suffix not in SUFFIXES:
        raise ValueError(f"unsupported file type {suffix or '(none)'}; use {', '.join(SUFFIXES)}")
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    names = library()
    for name, known in names.items():
        if known == sha256:
            return ImportResult(name, sha256, len(load_document(sha256)["pages"]), "unchanged")
    if suffix == ".pdf":
        pages = extract_pdf(path)
    else:
        pages = split_text(raw.decode("utf-8-sig", errors="replace"))
    if not pages:
        raise ValueError("no pages found")
    wanted = safe_name(path.name)
    name = _free_name(wanted, names)
    result = ImportResult(name, sha256, len(pages), "imported")
    if name != wanted:
        result.warnings.append(
            f"a different document is already called {wanted!r}; this one is {name!r}. "
            "Existing questions still point to the old one."
        )
    empty = [str(i) for i, text in enumerate(pages, 1) if not text]
    if empty:
        result.warnings.append(f"no extractable text (scanned or blank) on page(s) {', '.join(empty)}")
    store.write_json(
        store.study_dir() / "documents" / f"{sha256}.json", {"sha256": sha256, "pages": pages}
    )
    names[name] = sha256
    store.write_json(store.study_dir() / "library.json", names)
    return result


def expand(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for item in paths:
        path = Path(item)
        if path.is_dir():
            files += sorted(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in SUFFIXES)
        elif path.is_file():
            files.append(path)
        else:
            raise FileNotFoundError(f"no such file: {item}")
    return files


def remove(name: str) -> None:
    names = library()
    if name not in names:
        raise ValueError(f"no document named {name!r}")
    if store.is_split():
        raise ValueError("the split is frozen; documents can no longer be removed")
    if any(q["doc_sha"] == names[name] and q["status"] != "rejected" for q in store.load_questions()):
        raise ValueError(f"questions still use {name!r}")
    del names[name]  # the page file stays, it is harmless
    store.write_json(store.study_dir() / "library.json", names)

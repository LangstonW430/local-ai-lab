"""The pages a harness may read, with a small BM25 search. Holds no gold."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import NamedTuple


class Page(NamedTuple):
    document: str  # the name to cite
    page: int  # 1-based
    text: str  # UNTRUSTED


def _terms(text: str) -> list[str]:
    words = re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())
    # Very light plural folding: enough for "lanterns" to find "lantern".
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words]


class Corpus:
    K1 = 1.5
    B = 0.75

    def __init__(self, documents: dict[str, list[str]]):
        self._pages = tuple(
            Page(name, number, text)
            for name in sorted(documents)
            for number, text in enumerate(documents[name], 1)
        )
        self._counts = [Counter(_terms(p.text)) for p in self._pages]
        self._lengths = [sum(c.values()) for c in self._counts]
        self._average = (sum(self._lengths) / len(self._lengths)) if self._lengths else 0.0
        self._frequency = Counter(term for counts in self._counts for term in counts)

    def pages(self) -> tuple[Page, ...]:
        return self._pages

    def search(self, query: str, k: int = 5) -> list[Page]:
        """The k best pages, best first. Pages sharing no word with the query are left out."""
        total = len(self._pages)
        scored = []
        terms = set(_terms(query))
        for index, counts in enumerate(self._counts):
            score = 0.0
            for term in terms:
                tf = counts.get(term, 0)
                if tf:
                    df = self._frequency[term]
                    idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
                    norm = 1 - self.B + self.B * self._lengths[index] / self._average
                    score += idf * tf * (self.K1 + 1) / (tf + self.K1 * norm)
            if score > 0:
                scored.append((-score, index))
        return [self._pages[index] for _, index in sorted(scored)[: max(0, k)]]

"""Benchmarks by id. Each lives in lab/tasks/<id>/bench.py and exports create()."""

from __future__ import annotations

import importlib

from lab.core.types import Bench

BENCHES = ("internships", "study", "bugfix")


def get_bench(bench_id: str) -> Bench:
    if bench_id not in BENCHES:
        raise ValueError(f"unknown benchmark {bench_id!r}; choose from {', '.join(BENCHES)}")
    return importlib.import_module(f"lab.tasks.{bench_id}.bench").create()

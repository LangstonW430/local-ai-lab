"""`lab compare`: is one harness better than another? The method is in docs/comparing.md."""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass, field
from itertools import combinations

from lab.core.access import shows_task_detail
from lab.reports.data import Batch, ReportError, Side, exclusion_warning, load_batch, printable, side
from lab.reports.report import pct, table, time_per_solved
from lab.storage import Store

BOOTSTRAP = 10_000
FEW_TASKS = 10
# A difference in any of these means the two sides did not run on the same setup.
SETUP = ("client", "model_id", "model_file_hash", "context_length", "engine", "engine_version")
SAMPLING = ("temperature", "top_p", "thinking_requested", "max_tokens")


def bootstrap_interval(differences: list[float], seed: int = 0) -> tuple[float, float]:
    """95% percentile interval of the mean difference, resampling TASKS."""
    rng = random.Random(seed)
    n = len(differences)
    means = sorted(sum(rng.choices(differences, k=n)) / n for _ in range(BOOTSTRAP))
    return means[int(0.025 * BOOTSTRAP)], means[int(0.975 * BOOTSTRAP) - 1]


def sign_test(better: int, worse: int) -> float:
    """Two-sided exact sign test over the tasks that differ."""
    n = better + worse
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(better, worse) + 1))
    return min(1.0, 2 * tail / 2**n)


def _values(s: Side, key: str) -> set:
    if key in SAMPLING:
        return {r["settings"].get(key) for r in s.done}
    return {r[key] for r in s.done}


@dataclass
class Match:
    blocking: list[str] = field(default_factory=list)  # refuse unless forced
    flags: list[str] = field(default_factory=list)  # compare, but say so loudly


def match(a: Side, b: Side) -> Match:
    result = Match()
    if (a.batch.bench, a.batch.split) != (b.batch.bench, b.batch.split):
        raise ReportError(f"{a.label} is {a.batch.bench}/{a.batch.split} and {b.label} is "
                          f"{b.batch.bench}/{b.batch.split}; they cannot be compared")
    for key in SETUP:
        left, right = _values(a, key), _values(b, key)
        if len(left) > 1 or len(right) > 1 or left != right:
            shown = f"{sorted(map(str, left))} vs {sorted(map(str, right))}"
            result.blocking.append(f"{key} differs: {printable(shown, 200)}")
        elif left == {None}:
            result.flags.append(f"{key} is unknown, so it cannot be checked")
    hashes_a, hashes_b = a.task_hashes(), b.task_hashes()
    only = len(set(hashes_a) ^ set(hashes_b))
    edited = sum(hashes_a[t] != hashes_b[t] for t in set(hashes_a) & set(hashes_b))
    if only:
        result.blocking.append(f"{only} task(s) have results on one side only")
    if edited:
        result.blocking.append(f"{edited} task(s) were edited between the two (different fingerprints)")
    for key in SAMPLING:
        left, right = _values(a, key), _values(b, key)
        if left != right:
            result.flags.append(f"sampling/output setting {key} differs: "
                                f"{sorted(map(str, left))} vs {sorted(map(str, right))}")
    seeds = a.batch.config.get("seed"), b.batch.config.get("seed")
    if seeds[0] != seeds[1]:
        result.flags.append(f"batch seeds differ: {seeds[0]} vs {seeds[1]}")
    return result


def paired(a: Side, b: Side) -> dict[str, tuple[float, float]]:
    """task -> (rate in a, rate in b), only where the task is identical in both."""
    rates_a, rates_b = a.rates(), b.rates()
    hashes_a, hashes_b = a.task_hashes(), b.task_hashes()
    return {t: (rates_a[t], rates_b[t]) for t in sorted(set(rates_a) & set(rates_b)) if hashes_a[t] == hashes_b[t]}


@dataclass
class Noise:
    gap: float  # |pass rate difference| between two runs of the same setup
    changed: int  # tasks whose rate differed
    tasks: int
    source: str


def noise_between(a: Side, b: Side) -> Noise | None:
    """An A/A pair: the same harness files, tasks and setup, run as two batches."""
    if a.batch.id == b.batch.id or a.harness_hash != b.harness_hash:
        return None
    if (a.batch.bench, a.batch.split) != (b.batch.bench, b.batch.split) or match(a, b).blocking:
        return None
    pairs = paired(a, b)
    if not pairs:
        return None
    gap = abs(statistics.fmean(y - x for x, y in pairs.values()))
    return Noise(gap, sum(x != y for x, y in pairs.values()), len(pairs), f"{a.label} vs {b.label}")


def applies(a: Side, base: Side) -> bool:
    """A/A results only describe the setup and tasks they were measured on."""
    return all(_values(a, k) == _values(base, k) for k in SETUP) and a.task_hashes() == base.task_hashes()


def find_noise(store: Store, sides: list[Side], allow_locked: bool) -> Noise | None:
    """The largest gap among all A/A pairs of the harnesses being compared."""
    bench, split = sides[0].batch.bench, sides[0].batch.split
    batches: list[Batch] = [
        load_batch(store, row["id"], allow_locked=allow_locked, action="compare (noise)")
        for row in store.list_batches(bench=bench, split=split)
    ]
    found: list[Noise] = []
    for digest in {s.harness_hash for s in sides}:
        same = []
        for batch in batches:
            for name, (_, recorded) in batch.config.get("harnesses", {}).items():
                if recorded != digest:
                    continue
                try:
                    candidate = side(batch, name)
                except ReportError:
                    continue
                if candidate.done and applies(candidate, sides[0]):
                    same.append(candidate)
        found += [n for x, y in combinations(same, 2) if (n := noise_between(x, y))]
    return max(found, key=lambda n: (n.gap, n.changed), default=None)


def verdict(gain: float, interval: tuple[float, float] | None, noise: Noise | None) -> str:
    """interval is None on the check split, where only pass rates may be used."""
    if noise is None:
        return "NOISE UNMEASURED: no gain is claimed. Run an A/A pair (docs/comparing.md)."
    if abs(gain) <= noise.gap + 1e-12:
        return f"WITHIN NOISE: the difference is not larger than the A/A gap ({noise.gap * 100:.1f} points)."
    word = "gain" if gain > 0 else "loss"
    if interval is None:
        return (f"{word} larger than the A/A gap ({noise.gap * 100:.1f} points). Uncertainty over tasks "
                "is not shown on check; confirm on tune.")
    if interval[0] <= 0 <= interval[1]:
        return "NOT SHOWN: above the A/A gap, but the interval over tasks includes zero. More tasks are needed."
    return (f"{word.upper()}: above the A/A gap ({noise.gap * 100:.1f} points) and the interval over tasks "
            "excludes zero.")


def resolve(store: Store, spec: str, allow_locked: bool) -> Side:
    """`batch` or `batch:harness`."""
    batch_id, _, harness = spec.partition(":")
    batch = load_batch(store, batch_id, allow_locked=allow_locked, action="compare")
    if not harness:
        if len(batch.harnesses) != 1:
            raise ReportError(f"say which harness: {printable(batch_id)}:NAME "
                              f"(one of {', '.join(map(printable, batch.harnesses))})")
        harness = batch.harnesses[0]
    result = side(batch, harness)
    if not result.done:
        raise ReportError(f"{result.label} has no finished runs")
    return result


def compare_pair(base: Side, new: Side, noise: Noise | None, force: bool) -> str:
    found = match(base, new)
    # A pass rate over part of the check tasks, next to the full one, reveals single tasks.
    if not shows_task_detail(base.batch.split) and base.task_hashes() != new.task_hashes():
        raise ReportError("on the check split both sides need results for exactly the same, unchanged tasks")
    if found.blocking and not force:
        raise ReportError(f"{base.label} and {new.label} are not comparable:\n  " + "\n  ".join(found.blocking)
                          + "\n--force compares the identical tasks anyway, without a verdict.")
    lines = [f"baseline  {base.label}", f"candidate {new.label}"]
    lines += [w for s in (base, new) if (w := exclusion_warning(s))]
    lines += [f"!!! MISMATCH: {m}" for m in found.blocking]
    lines += [f"WARNING: {m}" for m in found.flags]
    pairs = paired(base, new)
    if not pairs:
        raise ReportError("the two sides share no identical task")
    before = statistics.fmean(x for x, _ in pairs.values())
    after = statistics.fmean(y for _, y in pairs.values())
    gain = after - before
    lines.append(f"pass rate (mean over {len(pairs)} tasks): {pct(before)} -> {pct(after)}, "
                 f"difference {gain * 100:+.1f} points")
    if found.blocking:
        lines.append("verdict: NO CLAIM: the setups differ (see MISMATCH above).")
        return "\n".join(lines)
    if not shows_task_detail(base.batch.split):
        lines.append(f"verdict: {verdict(gain, None, noise)}")
        return "\n".join(lines)

    differences = [y - x for x, y in pairs.values()]
    low, high = bootstrap_interval(differences)
    better, worse = sum(d > 0 for d in differences), sum(d < 0 for d in differences)
    lines += [
        f"95% bootstrap interval over tasks: {low * 100:+.1f} to {high * 100:+.1f} points",
        f"tasks better {better}, worse {worse}, same {len(pairs) - better - worse} "
        f"(sign test p = {sign_test(better, worse):.3f})",
        f"time per solved task: {time_per_solved(base.done)} -> {time_per_solved(new.done)}",
        "noise: unmeasured" if noise is None else
        f"noise: A/A gap {noise.gap * 100:.1f} points, {noise.changed} of {noise.tasks} tasks changed "
        f"({noise.source})",
        f"verdict: {verdict(gain, (low, high), noise)}",
    ]
    if len(pairs) < FEW_TASKS:
        lines.append(f"WARNING: only {len(pairs)} tasks. Treat any verdict as a hint.")
    changed = [[printable(t), pct(x), pct(y)] for t, (x, y) in pairs.items() if x != y]
    if changed:
        lines += ["", "Tasks that differ:", *table(["task", "baseline", "candidate"], changed)]
    return "\n".join(lines)


def compare(store: Store, specs: list[str], *, noise_specs: list[str] | None = None,
            allow_locked: bool = False, force: bool = False) -> str:
    """The first spec is the baseline; each further one is compared with it."""
    if len(specs) < 2:
        raise ReportError("give a baseline and at least one candidate")
    sides = [resolve(store, spec, allow_locked) for spec in specs]
    base = sides[0]
    given = None
    if noise_specs:
        first, second = (resolve(store, spec, allow_locked) for spec in noise_specs)
        same_work = (first.batch.bench, first.batch.split) == (base.batch.bench, base.batch.split)
        given = noise_between(first, second) if same_work and applies(first, base) else None
        if given is None:
            raise ReportError("--noise needs two different batches of the identical harness, with the same "
                              "benchmark, split, tasks and setup as the comparison")
    blocks = [compare_pair(base, new, given or find_noise(store, [base, new], allow_locked), force)
              for new in sides[1:]]
    if len(sides) > 2:
        blocks.append("Note: each extra candidate is another chance of a lucky result.")
    return "\n\n".join(blocks)

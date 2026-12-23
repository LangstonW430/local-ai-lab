"""`lab report`: what each harness did in one batch. See docs/comparing.md."""

from __future__ import annotations

import statistics
from typing import Any

from lab.core.access import shows_task_detail
from lab.reports.data import Batch, Side, exclusion_warning, printable, side


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    return ["  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
            for row in [header, ["-" * w for w in widths], *rows]]


def reported(rows: list[dict[str, Any]], column: str, unit: str = "", digits: int = 0) -> str:
    """Mean and range over the runs that reported a value. Unreported is never zero."""
    values = [r[column] for r in rows if r[column] is not None]
    if not values:
        return "unknown"
    low, high = min(values), max(values)
    text = f"mean {statistics.fmean(values):,.{digits}f}{unit} (range {low:,.{digits}f}-{high:,.{digits}f})"
    if len(values) < len(rows):
        text += f", reported by {len(values)} of {len(rows)} runs; rest unknown"
    return text


def time_per_solved(rows: list[dict[str, Any]]) -> str:
    """All time spent, failures included, divided by the runs that passed."""
    solved = sum(bool(r["passed"]) for r in rows)
    times = [r["total_time_s"] for r in rows]
    if not solved:
        return "n/a (nothing solved)"
    if any(t is None for t in times):
        return "unknown"
    return f"{sum(times) / solved:,.0f}s"


def solved_times(rows: list[dict[str, Any]]) -> str:
    values = [r["total_time_s"] for r in rows if r["passed"] and r["total_time_s"] is not None]
    if not values:
        return "n/a"
    return f"median {statistics.median(values):,.0f}s (range {min(values):,.0f}-{max(values):,.0f}s)"


def _details(s: Side) -> list[str]:
    rows = s.done
    lines = ["", f"== {s.label}"]
    if not rows:
        return lines + ["  no finished runs"]
    repeats: dict[int, list[bool]] = {}
    for row in rows:
        repeats.setdefault(row["repeat"], []).append(bool(row["passed"]))
    rates = [sum(v) / len(v) for v in repeats.values()]
    spread = f"{pct(min(rates))}-{pct(max(rates))} over {len(rates)} repeats" if len(rates) > 1 else "one repeat only"
    thinking = [r["thinking"] for r in rows]
    errors: dict[str, int] = {}
    for row in rows:
        if not row["passed"]:
            errors[str(row["error_type"])] = errors.get(str(row["error_type"]), 0) + 1
    partial = f" INCOMPLETE: {s.excluded} planned run(s) missing" if s.excluded else ""
    lines += [
        f"  pass rate          {pct(s.pass_rate())}  (mean over {len(s.by_task())} tasks, {len(rows)} runs; "
        f"{spread}){partial}",
        f"  time per solved    {time_per_solved(rows)}  (all run time / solved runs)",
        f"  solved run time    {solved_times(rows)}",
        f"  time to 1st token  {reported(rows, 'ttft_s', 's', 1)}",
        f"  steps              {reported(rows, 'steps', digits=1)}",
        f"  tokens read        {reported(rows, 'tokens_read')}",
        f"  tokens written     {reported(rows, 'tokens_written')}",
        f"  tokens reprocessed {reported(rows, 'tokens_reprocessed')}",
        f"  thinking           yes {thinking.count(True)}, no {thinking.count(False)}, unknown {thinking.count(None)}",
        "  failures           " + (", ".join(f"{k} {v}" for k, v in sorted(errors.items())) or "none"),
    ]
    scores = [r["score"] for r in rows]
    if any(v is not None for v in scores):
        by_task = [statistics.fmean(r["score"] or 0.0 for r in task) for task in s.by_task().values()]
        lines.append(f"  mean score         {statistics.fmean(by_task):.2f}  (failures without a score count 0)")
    if any(r["cost_usd"] is not None for r in rows):
        lines.append(f"  cost               ${sum(r['cost_usd'] or 0 for r in rows):.4f} (reported calls)")
    review = sum(bool(r["review_flag"]) for r in rows)
    if review:
        lines.append(f"  NOTE: {review} run(s) await your ruling and count as failed (lab study review)")
    if any(thinking):
        lines.append("  NOTE: thinking was detected although harnesses ask for none unless configured")
    return lines


def render(batch: Batch) -> str:
    sides = [side(batch, name) for name in batch.harnesses]
    head = f"batch {printable(batch.id)}: {batch.bench}/{batch.split}"
    warnings = [w for s in sides if (w := exclusion_warning(s))]
    if not shows_task_detail(batch.split):
        lines = [head, "(check split: pass rates only)", ""]
        lines += table(["harness", "pass rate"],
                       [[s.label, "hidden" if s.hidden else pct(s.pass_rate())] for s in sides])
        if batch.hidden_reason():
            lines += ["", f"pass rates hidden: {batch.hidden_reason()}"]
        return "\n".join(lines + [""] + warnings).rstrip()

    first = batch.rows[0] if batch.rows else {}
    lines = [head, f"model {printable(first.get('model_id') or 'unknown')}, context "
                   f"{first.get('context_length') or 'unknown'}, engine {printable(first.get('engine') or 'unknown')} "
                   f"{printable(first.get('engine_version') or '')}".rstrip()]
    lines += warnings
    if len({frozenset(s.by_task()) for s in sides}) > 1:
        lines.append("WARNING: the harnesses have finished different tasks; their pass rates are not comparable yet")

    tasks = sorted({task for s in sides for task in s.by_task()})
    by_task = [s.by_task() for s in sides]
    rows = []
    for task in tasks:
        cells = [printable(task)]
        for mine in by_task:
            runs = mine.get(task, [])
            if not runs:
                cells.append("-")
                continue
            times = [r["total_time_s"] for r in runs if r["total_time_s"] is not None]
            span = f"{min(times):.0f}-{max(times):.0f}s" if len(times) > 1 else f"{times[0]:.0f}s" if times else "unknown"
            cells.append(f"{sum(bool(r['passed']) for r in runs)}/{len(runs)} {span}")
        rows.append(cells)
    incomplete = " (INCOMPLETE)" if any(s.excluded for s in sides) else ""
    rows.append([f"mean over tasks{incomplete}", *[pct(s.pass_rate()) for s in sides]])
    lines += ["", "Passes per task (runs passed/finished, time):",
              *table(["task", *[printable(s.harness) for s in sides]], rows)]
    for s in sides:
        lines += _details(s)
    return "\n".join(lines)

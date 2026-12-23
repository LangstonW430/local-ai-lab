"""`lab power`: the chance that `compare` reports a GAIN of a given size.

The model is the temperature 0 case: one run per task, a rerun repeats itself, so the
interval over tasks and the sign test decide. Every possible split of the tasks into
better, worse and same is weighed by its probability and judged by `compare`'s own code,
so nothing here is sampled.
"""

from __future__ import annotations

import argparse
import math
from functools import lru_cache

from lab.reports.compare import MIN_TASKS, Noise, bootstrap_interval, verdict
from lab.reports.data import ReportError
from lab.reports.report import table

GAINS = (0.10, 0.20, 0.30)
BASELINE = 0.5
CHURN = 0.05
NEGLIGIBLE = 1e-6  # a split less likely than this cannot move a whole percent
_NOISE = Noise(0.0, 0, 0, "power", deterministic=True)


@lru_cache(maxsize=None)
def _is_gain(tasks: int, better: int, worse: int) -> bool:
    gain = (better - worse) / tasks

    def says(interval: tuple[float, float]) -> bool:
        return verdict(gain, interval, _NOISE, tasks, better, worse).startswith("GAIN")

    # The bootstrap is slow: skip it where even a perfect interval would not give a GAIN.
    if not says((1.0, 1.0)):
        return False
    differences = [1.0] * better + [-1.0] * worse + [0.0] * (tasks - better - worse)
    return says(bootstrap_interval(differences))


def chance(tasks: int, gain: float, baseline: float = BASELINE, churn: float = CHURN) -> float:
    """P(compare says GAIN). `churn` is the share of tasks the candidate loses although
    the baseline passed them; it wins back that share plus the gain."""
    up, down = gain + churn, churn
    if tasks < 1:
        raise ReportError("--tasks must be at least 1")
    if not (0 <= baseline <= 1 and gain >= 0 and churn >= 0
            and down <= baseline + 1e-12 and up <= 1 - baseline + 1e-12):
        raise ReportError(f"impossible: a baseline of {baseline:.0%} cannot gain {gain * 100:.0f} points "
                          f"with {churn:.0%} of tasks lost (lower --churn or change --baseline)")
    same = max(0.0, 1.0 - up - down)

    def log_term(count: int, p: float) -> float:
        if count == 0:
            return 0.0
        return count * math.log(p) if p > 0 else -math.inf

    total = 0.0
    for better in range(tasks + 1):
        for worse in range(tasks - better + 1):
            rest = tasks - better - worse
            weight = math.exp(math.lgamma(tasks + 1) - math.lgamma(better + 1) - math.lgamma(worse + 1)
                              - math.lgamma(rest + 1) + log_term(better, up) + log_term(worse, down)
                              + log_term(rest, same))
            if weight >= NEGLIGIBLE and _is_gain(tasks, better, worse):
                total += weight
    return min(1.0, total)


def render(task_counts: list[int], baseline: float = BASELINE, churn: float = CHURN) -> str:
    rows = [[str(n), *(f"{chance(n, g, baseline, churn):.0%}" for g in GAINS)] for n in task_counts]
    lines = [f"Chance that compare says GAIN (temperature 0, one run per task, baseline passes "
             f"{baseline:.0%}, candidate also loses {churn:.0%} of tasks).",
             *table(["tasks", *(f"+{g * 100:.0f} points" for g in GAINS)], rows)]
    if min(task_counts) < MIN_TASKS:
        lines.append(f"Under {MIN_TASKS} tasks compare never says GAIN.")
    return "\n".join(lines)


def _power(args: argparse.Namespace) -> int:
    print(render(args.tasks, args.baseline, args.churn))
    return 0


def register_cli(subparsers) -> None:
    parser = subparsers.add_parser("power", help="chance of detecting a 10, 20 or 30 point gain")
    parser.add_argument("tasks", nargs="+", type=int, help="number of tasks (several allowed)")
    parser.add_argument("--baseline", type=float, default=BASELINE, help="baseline pass rate, 0-1")
    parser.add_argument("--churn", type=float, default=CHURN,
                        help="share of tasks passed by the baseline that the candidate fails")
    parser.set_defaults(func=_power)

# Reports and comparisons

```
uv run python -m lab report                      # list batches
uv run python -m lab report --batch NAME
uv run python -m lab compare BASE CANDIDATE [CANDIDATE ...]
uv run python -m lab power TASKS [TASKS ...]    # chance of detecting a gain
```

Each side of `compare` is `BATCH` or `BATCH:HARNESS`; the first is the baseline.

## What the numbers are

- **Pass rate:** each task's pass rate over its repeats, then averaged over tasks. A task
  run more often does not count for more. `run`'s closing summary uses the same definition.
- **Time per solved task:** all run time, failures included, divided by runs that passed.
- **Unreported values** (tokens, time to first token) are shown as `unknown`, never 0.
- Infrastructure errors, unfinished and not-yet-run runs are left out, and rates are
  marked `INCOMPLETE`. Leaving runs out can raise a score, so `compare` refuses while
  either side has any. Run the batch again to complete it.
- Study rulings you have made are applied when reading; stored rows are not rewritten.
- **check:** pass rates only, nothing per task, and only for 5 or more tasks. No rate at
  all until every planned run of the batch is done and the plan covers the whole split
  (`--force` does not lift this). Both sides of a comparison need exactly the same tasks.
- **locked:** needs `--allow-locked`; each use is logged.

## Is the candidate better?

Small differences over a few dozen tasks are mostly luck. Where the luck comes from
depends on the temperature.

**Temperature 0 (all the baselines).** A rerun repeats itself, so there is nothing to
measure by running a harness twice, and repeats add nothing. `compare` then says
`deterministic, noise not measured`, applies no A/A gap, and lets the interval over tasks
and the sign test decide. It does this when an A/A pair at temperature 0 gave identical
results (same seed or not), and when both sides ran at temperature 0 and there is no pair.
The second case rests on the assumption that the setup is repeatable; if a pair does differ,
its gap is measured noise and counts as below.

```
uv run python -m lab run --bench study --harness plain --harness careful --seed 1 --batch study-1
uv run python -m lab compare study-1:plain study-1:careful
```

**Temperature above 0.** Run **the same harness twice** as two batches with different
`--seed` values (an A/A pair), with repeats. Without one `compare` says `NOISE UNMEASURED`.
A pair with the same seed and no task differing only replayed itself and is not counted.

`compare` finds A/A pairs by itself: two batches with identical harness files for one of the
compared harnesses, the same tasks, model file, context and engine. It takes the **largest**
gap among them. `--noise aa-1 aa-2` picks a pair instead. Both batches must be complete.

The verdict:

| Verdict | Means |
| --- | --- |
| `NOISE UNMEASURED` | Sampled runs and no A/A pair. No gain is claimed. |
| `WITHIN NOISE` | The difference is no larger than the A/A gap. |
| `INCONCLUSIVE` | Above the A/A gap, but fewer than 8 tasks, or the interval over tasks includes zero, or the sign test does not agree (p >= 0.05). |
| `GAIN` / `LOSS` | Above the gap, 8 or more tasks, the interval excludes zero and the sign test agrees. |

- **Paired:** both harnesses are compared task by task on identical tasks (same
  fingerprint), so task difficulty cancels.
- **Interval:** a 95% bootstrap that resamples *tasks* (not runs): repeats of one task are
  not independent evidence. It says how much the result depends on which tasks you happen
  to have. With few tasks it is rough and tends to be too narrow.
- **Sign test:** how likely this split of better and worse tasks is if neither were better.
  It needs at least 6 tasks that differ, all one way, to reach p < 0.05.
- **On check** only the pass rates and the A/A gap are used, so there is never a `GAIN` or
  `LOSS`: the most it says is that the difference is above the noise.
- **Thinking:** `compare` warns when thinking was observed on one side and not the other.

## How many tasks are enough?

`lab power` gives the chance that `compare` says `GAIN` when the candidate really is that
much better, at temperature 0 with one run per task. It weighs every possible split of the
tasks into better, worse and same and judges each with `compare`'s own code. It assumes
the baseline passes 50% and that the candidate also loses some tasks the baseline passed
(`--churn`, default 5%), winning those back elsewhere.

| Tasks | +10 points | +20 points | +30 points |
| --- | --- | --- | --- |
| 10 | 0% | 2% | 7% |
| 15 | 1% | 9% | 27% |
| 24 | 6% | 28% | 58% |
| 30 | 10% | 40% | 71% |
| 60 | 31% | 80% | 97% |
| 70 | 37% | 86% | 99% |

Churn matters as much as the number of tasks:

| Tasks | +20 points, 0% lost | 5% lost | 15% lost |
| --- | --- | --- | --- |
| 10 | 1% | 2% | 4% |
| 15 | 6% | 9% | 10% |
| 24 | 34% | 28% | 19% |
| 30 | 57% | 40% | 26% |
| 60 | 99% | 80% | 52% |
| 70 | 100% | 86% | 61% |

So 10 to 15 tasks (bug fixing today) detect only very large gains. A missed gain is the
likely outcome there, not evidence that the harness does nothing.

### How often is a claim wrong?

**Temperature 0.** Identical harnesses give identical results, so they never produce a
claim. A different candidate with no real gain, which wins as many tasks as it loses, gets
a `GAIN` this often (a `LOSS` equally often):

| Tasks lost and won, each | 10 | 15 | 24 | 30 | 60 | 70 tasks |
| --- | --- | --- | --- | --- | --- | --- |
| 5% | 0.0% | 0.0% | 0.0% | 0.1% | 0.6% | 0.8% |
| 15% | 0.1% | 0.3% | 0.8% | 1.0% | 1.5% | 1.5% |
| 25% | 0.4% | 0.9% | 1.2% | 1.4% | 1.5% | 1.6% |

**Sampled runs with one A/A pair.** Simulated with the verdict code: two *identical*
harnesses, 40,000 trials per cell, every run an independent pass or fail with its task's
own probability. "False claim" means `GAIN` or `LOSS`.

| False claims | 8 tasks, 1 repeat | 8, 3 | 12, 1 | 12, 3 | 24, 1 | 24, 3 |
| --- | --- | --- | --- | --- | --- | --- |
| Task pass chance uniform in 0-1 | 0.04% | 0.6% | 0.5% | 1.4% | 1.9% | 2.1% |
| Every task a coin flip | 0.4% | 1.1% | 1.2% | 2.0% | 2.5% | 2.4% |
| Each task always fails, always passes or is a coin flip (equal odds) | 0.00% | 0.00% | 0.03% | 0.1% | 0.4% | 1.0% |

So under these assumptions a claim between identical harnesses turned up in at most about
2.5% of comparisons, and much less often with few tasks. The assumptions are kind:
independent runs, no drift of the machine between batches, one candidate.

Limits to keep in mind:

- Without a measured gap, a small but consistent difference can be claimed: check that it
  matters to you. It is still a result about these tasks only.
- Every extra candidate, and every retuned version, is another chance of a lucky `GAIN`.
  Confirm on check, and at the end once on locked.
- The result is about these tasks on this machine.

## What is refused or flagged

Refused (`--force` shows the numbers for identical tasks, with no verdict): a different
client, model, model file hash, context length, engine or engine version; tasks edited or
present on one side only. Also refused: a side with missing runs (`--force` gives a verdict
labelled `FORCED ON INCOMPLETE DATA`). Flagged: different temperature, top_p, thinking, `max_tokens` or
seed, and setup values that are unknown.

The lab does **not** record CPU threads, GPU offload, batch size, power mode or other load
on the machine. Keep LM Studio's load settings the same between batches, and do not compare
times measured while the machine was busy with something else.

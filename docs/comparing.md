# Reports and comparisons

```
uv run python -m lab report                      # list batches
uv run python -m lab report --batch NAME
uv run python -m lab compare BASE CANDIDATE [CANDIDATE ...]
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

With 12 to 24 tasks and a few repeats, small differences are mostly luck. Measure that luck
first: run **the same harness twice** as two batches (an A/A pair).

```
uv run python -m lab run --bench study --harness plain --repeats 3 --seed 1 --batch aa-1
uv run python -m lab run --bench study --harness plain --repeats 3 --seed 2 --batch aa-2
uv run python -m lab run --bench study --harness plain --harness careful --repeats 3 --seed 1 --batch study-1
uv run python -m lab compare study-1:plain study-1:careful
```

`compare` finds A/A pairs by itself: two batches with identical harness files for one of the
compared harnesses, the same tasks, model file, context and engine. It takes the **largest**
gap among them. `--noise aa-1 aa-2` picks a pair instead. Both batches must be complete.

**Temperature 0.** With the same `--seed`, the two runs of an A/A pair can simply replay
each other: the noise reads as zero because nothing was sampled. A pair with the same seed
and no task differing is therefore not counted, and `compare` says so. Give the second
batch another `--seed`. At temperature 0 even that may change nothing. A gap of zero from
different seeds is accepted, but then it only says that a rerun is repeatable, not that a
difference would carry over to other tasks: rely on the interval, the sign test and more
tasks. To measure how touchy a harness is, run an A/A pair of a copy of it with a
temperature above 0 (that is a different harness, so compare copies with copies).

The verdict:

| Verdict | Means |
| --- | --- |
| `NOISE UNMEASURED` | No A/A pair. No gain is claimed. |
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

### How often is a claim wrong?

Simulated with the verdict code itself: two *identical* harnesses, one A/A pair, 40,000
trials per cell, every run an independent pass or fail with its task's own probability.
"False claim" means `GAIN` or `LOSS`.

| False claims | 8 tasks, 1 repeat | 8, 3 | 12, 1 | 12, 3 | 24, 1 | 24, 3 |
| --- | --- | --- | --- | --- | --- | --- |
| Task pass chance uniform in 0-1 | 0.04% | 0.6% | 0.5% | 1.4% | 1.9% | 2.1% |
| Every task a coin flip | 0.4% | 1.1% | 1.2% | 2.0% | 2.5% | 2.4% |
| Each task always fails, always passes or is a coin flip (equal odds) | 0.00% | 0.00% | 0.03% | 0.1% | 0.4% | 1.0% |

So under these assumptions a claim between identical harnesses turned up in at most about
2.5% of comparisons, and much less often with few tasks. The assumptions are kind:
independent runs, no drift of the machine between batches, one candidate. These figures say
nothing about how often a real gain is detected.

Limits to keep in mind:

- One A/A pair is a single sample of the noise; it can come out as 0 by chance. That is why
  the interval must also agree.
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

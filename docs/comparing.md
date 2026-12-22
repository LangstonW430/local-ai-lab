# Reports and comparisons

```
uv run python -m lab report                      # list batches
uv run python -m lab report --batch NAME
uv run python -m lab compare BASE CANDIDATE [CANDIDATE ...]
```

Each side of `compare` is `BATCH` or `BATCH:HARNESS`; the first is the baseline.

## What the numbers are

- **Pass rate:** each task's pass rate over its repeats, then averaged over tasks. A task
  run more often does not count for more.
- **Time per solved task:** all run time, failures included, divided by runs that passed.
- **Unreported values** (tokens, time to first token) are shown as `unknown`, never 0.
- Infrastructure errors, unfinished and not-yet-run runs are left out and warned about.
  Run the batch again to complete it.
- Study rulings you have made are applied when reading; stored rows are not rewritten.
- **check:** pass rates only, nothing per task, and only for 5 or more tasks. Both sides of
  a comparison need exactly the same tasks.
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
gap among them. `--noise aa-1 aa-2` picks a pair instead. Use different seeds, though at
temperature 0 a seed may change nothing.

The verdict:

| Verdict | Means |
| --- | --- |
| `NOISE UNMEASURED` | No A/A pair. No gain is claimed. |
| `WITHIN NOISE` | The difference is no larger than the A/A gap. |
| `NOT SHOWN` | Above the A/A gap, but the interval over tasks includes zero. |
| `GAIN` / `LOSS` | Above the gap, and the interval excludes zero. |

- **Paired:** both harnesses are compared task by task on identical tasks (same
  fingerprint), so task difficulty cancels.
- **Interval:** a 95% bootstrap that resamples *tasks* (not runs): repeats of one task are
  not independent evidence. It says how much the result depends on which tasks you happen
  to have. With few tasks it is rough and tends to be too narrow.
- **Sign test:** how likely this split of better and worse tasks is if neither were better.
- **On check** only the pass rates and the A/A gap are used, so the verdict is weaker.

Limits to keep in mind:

- One A/A pair is a single sample of the noise; it can come out as 0 by chance. That is why
  the interval must also agree.
- Every extra candidate, and every retuned version, is another chance of a lucky `GAIN`.
  Confirm on check, and at the end once on locked.
- The result is about these tasks on this machine.

## What is refused or flagged

Refused (`--force` shows the numbers for identical tasks, with no verdict): a different
client, model, model file hash, context length, engine or engine version; tasks edited or
present on one side only. Flagged: different temperature, top_p, thinking, `max_tokens` or
seed, and setup values that are unknown.

The lab does **not** record CPU threads, GPU offload, batch size, power mode or other load
on the machine. Keep LM Studio's load settings the same between batches, and do not compare
times measured while the machine was busy with something else.

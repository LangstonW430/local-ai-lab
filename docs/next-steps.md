# Next steps

Run everything from the repository root in PowerShell.

**About the times.** The first calibration ran on 2026-12-22 with Qwen3.6-35B-A3B on the
CPU engine at 32,768 context: about 80 tokens/s reading and 20 tokens/s writing. Times
below for benchmarks A and B are estimates from those speeds.

## 0. The repository

Everything is on `main`, which is pushed to GitHub. Work on a branch and merge when the
tests pass. A new clone needs `git config core.hooksPath .githooks` to get the checks.

## 1. Load the model

```powershell
lms runtime select llama.cpp-win-x86_64-avx2@2.89.0 # CPU engine; the calibration used it
lms load qwen3.6-35b-a3b --gpu off -c 32768
lms server start
uv run python -m lab preflight
```

Keep that runtime for every run you intend to compare: results record it and are not
comparable across engines. The model takes about 22 GB and leaves a 32 GB machine very
short of memory, so close what you can and unload it (`lms unload --all`) afterwards.

Calibration, on the 10 bug-fixing tune tasks, one run each:

| Harness | Passed | Mean time per task |
| --- | --- | --- |
| plain | 6 of 10 | 28 s |
| careful | 7 of 10 | 112 s |
| agent | 9 of 10 | 93 s |

The tasks are neither too easy nor too hard for plain, but the agent leaves room for only
one more task, so a gain over it cannot be detected here. Careful failed twice by using up
its 4,096-token reply before writing a file (`max_tokens` in `harness.toml`).

## 2. Back up the locked tasks (1 min)

They exist only on this disk. Git does not have them.

```powershell
Compress-Archive -Path locked -DestinationPath "$env:USERPROFILE\Documents\lab-locked-backup.zip" -Force
```

Repeat after steps 3 and 4, which add locked labels and questions. Copy the file to another
drive or private storage.

## 3. Label internship postings (your time)

200 postings are collected. Label any 150; the rest are spares for ones you skip.

```powershell
uv run python -m lab internships label
uv run python -m lab internships split      # 60 tune, 20 check, 70 locked
```

A few days later, measure how often you agree with yourself:

```powershell
uv run python -m lab internships label --relabel
uv run python -m lab internships agreement
```

Your self-agreement is a realistic ceiling for any harness.

## 4. Add your study material (your time)

```powershell
uv run python -m lab study import path\to\notes.pdf path\to\more.md
uv run python -m lab study questions add --document <name> --page 1
uv run python -m lab study split --allow-locked     # after about 60 approved questions
```

## 5. Check the bug-fixing tasks (about 10 min, no model)

```powershell
uv run python -m lab bugfix validate --split tune
uv run python -m lab bugfix validate --split check
```

Try a few tune tasks yourself: the tasks and difficulty ratings were written by Claude and
no person has reviewed them.

## 6. Measure the baselines on tune

The baselines run at temperature 0, where a rerun repeats itself: one run per task, and no
noise runs. [comparing.md](comparing.md) says how verdicts are decided and how large a gain
each number of tasks can detect.

```powershell
# 60 postings x 2 harnesses: about 1 h
uv run python -m lab run --bench internships --split tune --harness plain --harness careful --seed 1 --batch int-base-1

# 24 questions x 2 harnesses: about 15 min
uv run python -m lab run --bench study --split tune --harness plain --harness careful --seed 1 --batch study-base-1

# Bug fixing: about 1 h. The same command resumes it.
uv run python -m lab run --bench bugfix --split tune --harness careful --harness agent --harness pi --seed 1 --batch bug-base-1

uv run python -m lab compare int-base-1:plain int-base-1:careful
```

The bug-fixing batch is 30 runs. `compare` refuses a batch that is
not finished.

## 7. Design your harness

Copy `harnesses/template`, read [writing-a-harness.md](writing-a-harness.md), and iterate on
**tune** only. Read **check** (pass rate only) when you think you have a gain. Use
**locked** once, at the end:

```powershell
uv run python -m lab run --bench bugfix --split locked --allow-locked --harness careful --harness <yours> --batch final-1
```

## Second model

```powershell
lms unload --all
lms load qwen/qwen3.5-9b --gpu off -c 32768
```

Use new batch names. `harnesses/pi/harness.toml` has a `context_window` that must match the
loaded context.

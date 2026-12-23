# Next steps

Run everything from the repository root in PowerShell.

**About the times.** No real model run has happened yet. Model times below are rough
estimates from about 100 tokens/s reading and 20 tokens/s writing, with thinking off. Your
first runs give real numbers; use those.

## 0. Review and publish

Nothing has been pushed. `main` still has only the first commit, with a weak `.gitignore`
and no hooks, so **do not switch to `main` and commit there** before merging `lab-build`.

```powershell
git log --oneline main..lab-build
git push -u origin lab-build      # then merge it into main
```

## 1. Load the model and do the first real runs (about 10-20 min)

```powershell
lms runtime ls                                      # Vulkan was selected on 2026-12-22
lms runtime select llama.cpp-win-x86_64-avx2@2.89.0 # CPU engine, if that is what you want
lms load qwen3.6-35b-a3b --gpu off -c 32768
lms server start
uv run python -m lab preflight
```

Keep that runtime for every run you intend to compare: results record it and are not
comparable across engines.

```powershell
# Benchmark B's made-up sample, 5 runs: about 3 min
uv run python -m lab run --bench study --split tune --harness plain --batch first-study

# One bug-fixing task with the tool agent: about 5-15 min (limit 30 min)
uv run python -m lab run --bench bugfix --split tune --task t01 --harness agent --batch first-bugfix

uv run python -m lab report --batch first-study
uv run python -m lab report --batch first-bugfix
```

Then open the transcript for `t01` under `data\transcripts\tune\first-bugfix\` and check
that tool calls parsed and that "thinking" is reported as you expect. Neither has been
tried against the real model.

## 2. Back up the locked tasks (1 min)

They exist only on this disk. Git does not have them.

```powershell
Compress-Archive -Path locked -DestinationPath "$env:USERPROFILE\Documents\lab-locked-backup.zip" -Force
```

Repeat after steps 3 and 4, which add locked labels and questions. Copy the file to another
drive or private storage.

## 3. Label internship postings (your time)

150 postings are collected. You need at least 100 labels.

```powershell
uv run python -m lab internships label
uv run python -m lab internships split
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

Measure noise first: the same setup twice, with different seeds.

```powershell
# about 25 min each
uv run python -m lab run --bench internships --split tune --harness plain --seed 1 --batch aa-int-1
uv run python -m lab run --bench internships --split tune --harness plain --seed 2 --batch aa-int-2

# 40 tasks x 2 harnesses, one repeat: about 50 min
uv run python -m lab run --bench internships --split tune --harness plain --harness careful --seed 1 --batch int-base-1

# 24 questions x 2 harnesses x 3 repeats: about 1 h
uv run python -m lab run --bench study --split tune --harness plain --harness careful --repeats 3 --seed 1 --batch study-base-1

# Bug fixing is the slow one. Run overnight; the same command resumes it.
uv run python -m lab run --bench bugfix --split tune --harness careful --harness agent --harness pi --seed 1 --max-hours 8 --batch bug-base-1

uv run python -m lab compare int-base-1:plain int-base-1:careful
```

The bug-fixing batch is 30 runs; expect roughly 4-6 h. `compare` refuses a batch that is
not finished.

## 7. Design your harness

Copy `harnesses/template`, read [writing-a-harness.md](writing-a-harness.md), and iterate on
**tune** only. Read **check** (pass rate only) when you think you have a gain. Use
**locked** once, at the end:

```powershell
uv run python -m lab run --bench bugfix --split locked --allow-locked --harness careful --harness <yours> --repeats 3 --batch final-1
```

## Second model

```powershell
lms unload --all
lms load qwen/qwen3.5-9b --gpu off -c 32768
```

Use new batch names. `harnesses/pi/harness.toml` has a `context_window` that must match the
loaded context.

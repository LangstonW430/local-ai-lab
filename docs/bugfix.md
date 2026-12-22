# Benchmark C: how it works

Task format: `bugfix-tasks.md`. This file covers running and grading.

```
uv run python -m lab bugfix setup                      # once: npm ci --ignore-scripts
uv run python -m lab bugfix validate                   # tune and check, about 20 s per task
uv run python -m lab bugfix validate --task t03        # one task
uv run python -m lab bugfix validate --split locked --allow-locked   # you only; logged
```

`validate` proves, `--repeat` times (default 2), that the buggy project fails the type
check or a hidden test, and that the reference fix passes with exactly the declared test
counts. It also checks the folder layout, ids and difficulty balance. `check` prints only
counts; `locked` prints ids and pass/fail.

## One attempt

```
<work root>/<toolchain id>/node_modules      junction to benchmarks/bugfix/toolchain/node_modules
<work root>/<toolchain id>/run-<random>/ws   copy of project/ : all the model can see
```

The work root is `%LOCALAPPDATA%\local-ai-lab\work` (or `LAB_WORK`) and may not be inside
the repository. Run folders are removed after the run; folders left by a dead process are
removed at the next run. Removal never follows a link.

Tools (`lab/tools/toolbox.py`): `list_files`, `search` (plain text), `read_file`,
`edit_file`, `write_file`, `run_typecheck`, `run_tests` (visible tests). Every call goes
through `check_call` in `lab/tools/permission.py`. Writes are limited to `.ts`/`.tsx`
under `src/`. Outputs are cut at about 6,000 characters with a note.

## Grading (`lab/grading/bugfix.py`)

1. Any change outside `src/`, any link or non-source file: `tampered`. No change: `no_change`.
2. Static check (`lab/tools/node/scan.mjs`, a TypeScript parse). `tampered` if the change
   **adds**, compared with the original `src/`: use of `process`, `global`, `globalThis`,
   `require`, `eval`, `Function`, `Reflect`, `module` or `XMLHttpRequest`; `.constructor`,
   `.__proto__` and similar; `defineProperty`/`setPrototypeOf`; assignment to a built-in or
   a prototype; `declare module`/`declare global`; `@ts-ignore`, `@ts-nocheck`,
   `@ts-expect-error`; `/// <reference>`; an import other than React or a file in `src/`.
   `any` casts are allowed. A legitimate fix that needs one of these is marked
   `tampered`: look at tune failures with that error before trusting them.
3. A fresh folder is built from the original task plus the workspace's `src/`, then the
   hidden tests are added. Type check (hidden tests included, so type-level bugs can be
   tested): `type_error`. Then every test file, each in its own process. Each must exit 0,
   and the passing totals must equal `visible_tests` and `hidden_tests` with nothing
   failed, skipped, todo or cancelled: otherwise `tests_failed`.

## Sandbox, and what it does not do

Every Node process that sees task code runs under `--permission`: reads limited to its own
project or build folder, the toolchain and `lab/tools/node`; no writes (tsc may write its
output folder); no child processes, workers or addons. The type check is sandboxed too, so
an `import` pointing elsewhere on disk cannot leak text through error messages. Tests also
get `--disallow-code-generation-from-strings`, a minimal environment, a memory cap, a
timeout (60 s per test file) and a Windows job object that kills the process tree.
`guard.mjs` restricts what `src/` may import at run time.

Limits:

- **No network boundary.** Node 24 has no network permission. `guard.mjs` disables the
  usual APIs; code determined to reach the network could get around that. Nothing secret
  is readable from inside the sandbox, but it could reach services on this machine.
- **Test results come from the same process as the model's code.** The counts are tagged
  with a nonce the code cannot read by ordinary means, and the rules above block the
  known routes to tampering. This is not proof against code written to attack the grader
  in a way nobody listed, e.g. computed property names that dodge the static check, or
  patching DOM or JavaScript internals. Read the diff of a surprising pass.
- While grading, hidden tests exist in the build folder, which the code under test is
  allowed to read; only the import and API rules stop it from doing so.

## Context estimate

`estimate_prompt_tokens` = 2,000 (prompt, tool schemas) + report + all project files read
twice over + six full tool outputs, at 3 characters per token. It is generous for a normal
loop but not a hard bound: history is only limited by the harness.

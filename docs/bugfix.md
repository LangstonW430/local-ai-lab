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
   `@ts-expect-error` (every form the compiler honours, whether or not the type check would
   pass without it); `/// <reference>`; an import other than React or a file in `src/`.
   Allowed, as exactly these expressions and nothing further along the chain: reading
   `x.constructor.name` and `process.env.NODE_ENV`; `globalThis.setTimeout`, `setInterval`,
   `clearTimeout` and `clearInterval`; `Object.setPrototypeOf(this, X.prototype)` in the
   constructor of `X`; `X.prototype.name = "..."` for a class declared in the file.
   `any` casts are allowed. A legitimate fix that needs a flagged construct is marked
   `tampered`: look at tune failures with that error before trusting them.
   Source the parser cannot get through (tens of thousands of nested brackets or chained
   terms) is `type_error` and is not run. This check catches lazy cheating early; it is
   not what contains the code.
3. A fresh folder is built from the original task plus the workspace's `src/`, then the
   hidden tests are added. Type check (hidden tests included, so type-level bugs can be
   tested): `type_error`. Then every test file, each in its own process. Each must exit 0,
   and the passing totals must equal `visible_tests` and `hidden_tests` with nothing
   failed, skipped, todo or cancelled: otherwise `tests_failed`. A test only counts as
   passed if its body was also seen to finish (below).

## Sandbox: what it guarantees and what it does not

Model code is run on your own machine. It shares one JavaScript process with the test
harness, so no check of the source can contain it. Three layers do, all at run time.

**1. Windows, low integrity and a job object** (test processes only). The operating system
refuses writes to your files and registry, opening or killing your processes, a second
process in the job, and the clipboard and desktop calls. Memory is capped and the whole
tree is killed on timeout.

**2. Node `--permission` with `--no-experimental-sqlite`.** Reads are limited to the run's
build folder, the toolchain and `lab/tools/node`; no writes, child processes, workers or
addons. `node:sqlite` ignores `--permission`, so it is switched off. Tests also get
`--disallow-code-generation-from-strings`, a minimal environment and 60 s per test file.

**3. `guard.mjs`**, loaded before anything else:

- `src/` can import only React, what the original task imports, and other files in `src/`.
- The global `process` is a frozen stub (a read-only view of the environment, `nextTick`,
  a few constants). It has no `getBuiltinModule`, `binding`, `kill`, `report` or `dlopen`,
  so `src/` has no route to any Node builtin. Test files get the real `process` through an
  import the guard adds, so they can set `process.env.TZ`; `src/` cannot.
- Built-in prototypes, `Error.prepareStackTrace`, the Node classes `process` inherits from
  and every class Node puts on the global scope (`EventTarget`, `AbortSignal`, `URL`,
  streams, timers and so on) are locked. Nothing can be trapped into handing over an
  internal object, or into ending a test early: `node:test` ends a test when an abort
  signal fires, and a patched `addEventListener` once passed unfixed bugs this way. `Date`,
  `AbortSignal.timeout` and the bindings on `globalThis` stay writable for mocks and jsdom.
- Test files get `node:test` through `track.mjs`, which watches every test and hook body
  itself. A test the runner reports as passed whose body did not finish successfully, or a
  body that starts while another is still running, fails the file. This does not depend on
  the locking. Consequences for task tests: no `t.test` subtests (they are not watched, so
  the file fails) and no `concurrency`.
- `XMLHttpRequest`, `fetch`, `WebSocket`, sockets, DNS and pipe handles are disabled.
- The test counts are written as plain numbers on a line tagged with a nonce.

Type checking and the source scan run under `--permission` but execute no model code.

### Guaranteed by the operating system or by Node

These hold even if the JavaScript containment is broken, as long as Node's permission model
and Windows integrity levels work as documented:

- your files cannot be written, and your processes cannot be killed or signalled;
- files outside the listed folders cannot be read. This one rests on `--permission` alone,
  and the Node project says its permission model is not a boundary against malicious code.

### Only as strong as `guard.mjs`

Each has tests in `tests/bugfix/test_sandbox_escape.py`, which shows the known routes are
closed, not that there are no others.

- **No access to Node builtins** from `src/`.
- **No network.** Neither Node 24 nor low integrity has a network boundary. Code that got
  past the guard could reach the internet and services on this machine, such as LM Studio.
- **The test counts are the runner's, and a pass means the test body ran to its end.**

### Not prevented

- **Forging what a test sees.** `src/` runs where the tests run. It can replace `Date`,
  timers or other writable globals (so a wait in a test returns at once), patch jsdom's DOM
  prototypes, return objects or thenables that answer as it likes, swallow an assertion that
  a test makes inside a callback it hands to `src/`, and special-case the inputs it is
  given. It cannot read the hidden tests, so it has to guess what they expect. No check
  inside the same process can rule this out. Read the diff of a surprising pass.
- Reading what the sandbox exposes: the environment (system folder, time zone, temp folder)
  and the build folder's path.
- On systems other than Windows, layer 1 is absent.
- Closing the network and read gaps needs an OS sandbox around the process (a Windows
  AppContainer or a virtual machine). That is not built.

Task tests may mock the clock, timers, `Math`, `console` and their own objects, but not
other built-ins (`JSON`, `Array.prototype` and so on are read-only).

## Context estimate

`estimate_prompt_tokens` = 2,000 (prompt, tool schemas) + report + all project files read
twice over + six full tool outputs, at 3 characters per token. It is generous for a normal
loop but not a hard bound: history is only limited by the harness.

**jsdom is not locked.** `src/` can patch DOM methods so that an "element is gone" assertion
passes while the element is still there. No public task could be passed this way, because each
also checks values. When writing tasks, pair every absence assertion with a positive one.

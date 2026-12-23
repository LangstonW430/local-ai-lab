# Architecture

## Flow of one run

```
runner ── picks (task, harness, repeat, seed) ── writes a 'running' row
  └─ bench.open_attempt(task)        temporary workspace / read-only resources
       └─ harness.run(ctx)           ctx.chat() and ctx.call_tool() only
       └─ attempt.grade(answer)      hidden data is first touched here
  └─ row becomes 'done' (or 'infra_error'), saved immediately
```

## Modules

| Path | Holds |
| --- | --- |
| `lab/core/` | shared types, harness context and accounting, config, split access, schema |
| `lab/clients/` | LM Studio, llama.cpp server, optional Anthropic, fake |
| `lab/storage/` | SQLite access; the only module that writes SQL |
| `lab/runner/` | batches, ordering, resume, preflight, model lock |
| `lab/tasks/<bench>/` | loading tasks, collection and authoring tools, `bench.py` |
| `lab/grading/<bench>.py` | pure grading functions: gold + output in, `GradeResult` out |
| `lab/tools/` | file tools and the single permission check |
| `lab/harnesses/` | shared harness code (prompt, tool agent, external adapter) |
| `lab/reports/` | split-aware reports and comparison |
| `harnesses/<name>/` | versioned harness config, prompts, optional hooks |
| `benchmarks/bugfix/` | public tune and check tasks and the Node toolchain |
| `data/` (ignored) | database, transcripts, postings, labels, documents |
| `locked/` (ignored) | every locked task, label and question, plus `access.log` |

## Contracts

The code in `lab/core/types.py`, `context.py`, `harness.py`, `access.py` and `schema.sql`
is the authority. In short:

**Bench** (`lab/tasks/<id>/bench.py`, exports `create() -> Bench`)
- `load_tasks(split)` returns `Task`s with no gold in them. `Task.instructions` states the
  output format and is identical for every harness. `Task.content` is untrusted.
- `Task.id` must be neutral. `Task.fingerprint` hashes everything, gold included.
- `open_attempt(task)` is a context manager that cleans up after itself.
- `Attempt.grade(answer)` returns `GradeResult`. Format errors are `format_error`, never
  `wrong_answer`.

| Bench | `resources` | `tools` | answer |
| --- | --- | --- | --- |
| internships | none | none | JSON `{"eligible","deadline","fit","reason"}` |
| study | `corpus`: `.pages()`, `.search(query, k)` | none | JSON `{"answer","document","page"}` |
| bugfix | none | list, search, read, edit, write, typecheck, test | ignored; workspace is graded |

**Harness**: `harnesses/<name>/harness.toml` plus a class with `run(ctx) -> HarnessResult`.
All model and tool use goes through `ctx`, which enforces `max_steps` and `timeout_s` and
records tokens, time to first token, thinking and the transcript.

```toml
name = "plain"
version = "1"                      # bump on any change
entry = "lab.harnesses.prompt:PromptHarness"   # or "hooks.py:Class"
benches = ["internships", "study", "bugfix"]
thinking = false
tools = ["read_file"]              # optional; omit for all the bench offers
[limits]
max_steps = 1
timeout_s = 900
max_tokens = 1024
[sampling]
temperature = 0.0
[prompts]
system = "system.md"
"system.bugfix" = "bugfix.md"      # per-bench override
[options]                          # free-form, read by hooks
```

**Client**: `server_info()` and `chat(request, timeout_s)`. Unreported values are `None`.
Raise `ClientError` for infrastructure trouble (the runner retries later),
`ContextOverflow` or `ClientTimeout` for outcomes that count as a failed run. Two optional
attributes refine this: `ClientError.server_reply` (the server answered with an error the
request may have caused) and `ClientTimeout.received` (False: no token arrived, so the
server is taken to be hung).

**Commands**: a module adds subcommands with `register_cli(subparsers)` and
`set_defaults(func=...)`; `lab/cli.py` lists the modules. Command groups: `run`,
`preflight` (runner); `internships`, `study`, `bugfix`; `report`, `compare` (reports).

## Splits

`lab.core.access.require_access()` must run before anything reads or runs a split.
tune: all visible. check: pass rate only. locked: `--allow-locked`, every use logged.

## Results and resume

One row per (batch, task, harness, version, repeat). Re-running a batch skips rows that are
`done` and redoes `running` (crashed) and `infra_error` rows, the latter last. A row's
`server_failures` survives the redo; at 3 it becomes `done` with `server_error`. A batch refuses to resume if
the task, harness hash, model, context size or seed no longer match what it started with.

`tokens_read` is all prompt tokens sent; `tokens_reprocessed` is those the engine evaluated
again although an earlier call of the run had processed them. Either is NULL if the engine
does not report enough.

## Trust boundaries

- **The model's code runs when its tests run.** Every Node process that loads task code
  uses `--permission` with read access limited to the build folder and toolchain: no file
  writes, child processes, workers or native addons. Node 24 does not restrict the network;
  see `decisions.md`. The environment passed to it contains no secrets.
- Tool paths are resolved and confined to the workspace. No shell tool exists.
- Hidden tests and reference fixes are never copied into a workspace. Grading copies only
  the model's allowed source changes into a fresh directory, then adds hidden tests.
- Untrusted text is never executed, used as a path, or interpreted as terminal control
  sequences when displayed.

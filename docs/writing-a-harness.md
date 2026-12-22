# Writing a harness

A harness is what stands between a task and the model: the prompt, the loop, what it does
with the reply. The lab measures it against the baselines on the same model and hardware.

```
harnesses/
  plain/     one prompt, one call, nothing added
  careful/   the same data and mechanics, with a carefully written system prompt
  agent/     a minimal general tool-using agent (bugfix)
  pi/        the Pi coding agent (bugfix)
  template/  copy this
  example/   worked example: check the result and retry
```

## Start

```
cp -r harnesses/template harnesses/mine      # then set name = "mine" in harness.toml
uv run python -m lab run --bench study --harness mine --batch smoke-mine --client fake
uv run python -m lab report --batch smoke-mine
```

`--client fake` calls no model (every reply is `{}`), so it only shows that the harness
loads and runs. Every run fails. Drop `--client fake` to use the loaded model. A batch
keeps the client it started with, so use a new `--batch` name then.

## harness.toml

| Field | Meaning |
| --- | --- |
| `name` | Shown in reports. Unique within a batch. |
| `version` | A string. Bump it on any change. |
| `entry` | `"hooks.py:Class"` (in the folder) or `"package.module:Class"`. |
| `benches` | Any of `internships`, `study`, `bugfix`. |
| `thinking` | What is requested (`false`). Whether the model thought is judged from its output. |
| `tools` | Optional list of tool names to offer. Left out: all the bench has. |
| `[limits] max_steps` | Model calls per run (default 1). |
| `[limits] timeout_s` | Wall time per run (default 900). |
| `[limits] max_tokens` | Per reply (default 1024). Preflight adds it to the prompt estimate. |
| `[sampling] temperature`, `top_p` | Defaults 0.0 and unset. |
| `[prompts]` | `key = "file"`; `"system.bugfix" = "file"` overrides `system` for that bench. |
| `[options]` | Anything; read it from `ctx.config.options`. |

## The class

```python
class Harness:
    def run(self, ctx) -> HarnessResult: ...
```

A new object is made for every run; keep state in local variables.

| `ctx` | |
| --- | --- |
| `task.instructions` | The required output format. The same for every harness: include it. |
| `task.content` | The posting, question or bug report. **Untrusted.** |
| `task.id`, `task.bench`, `task.split`, `task.difficulty` | |
| `config` | The loaded `harness.toml`: `config.prompt(key, task.bench)`, `config.options`, limits. |
| `chat(messages, tools=False)` | One model call. `tools=True` offers the allowed tools. Returns `content`, `reasoning`, `tool_calls`, `finish_reason`, `usage`. |
| `call_tool(call)` | Run one `ToolCall(id, name, arguments)`. Returns `ok`, `output`, `denied`. Never raises for bad input. |
| `tool_specs()` | The tools this run may use. |
| `resources` | Bench-specific read-only helpers. |
| `workspace` | The throwaway task copy (bugfix), else `None`. Change files through `call_tool`. |
| `metrics.steps` | Model calls so far. |
| `time_left()` | Seconds before the timeout. |
| `log(event, **data)` | Add a line to the transcript. |
| `seed` | Already applied to every `chat` call. |

`chat` and `call_tool` raise `LimitReached` when the run is over its limits; the run then
**fails**, whatever state the files are in. To keep work done so far, stop yourself first:
loop `while ctx.metrics.steps < ctx.config.max_steps`, run the last reply's tool calls and
return. Do not catch `LimitReached` to carry on. `chat` raises `ContextOverflow` when the
prompt does not fit: shorten the history and retry, or let it fail the run.

Everything a harness does with the model must go through `ctx.chat`, or limits, tokens,
timings and the transcript are wrong.

## Benchmarks

| Bench | `resources` | Tools | What is graded |
| --- | --- | --- | --- |
| `internships` | none | none | `HarnessResult.answer`: JSON `{"eligible","deadline","fit","reason"}` |
| `study` | `corpus` | none | answer: one JSON object `{"answer","document","page"}` |
| `bugfix` | none | see below | the files in the workspace; `answer` is ignored |

`corpus.search(query, k)` returns the `k` best pages (BM25) and `corpus.pages()` all of
them; a page has `.document`, `.page`, `.text`. Page text is untrusted.

| Tool | Arguments |
| --- | --- |
| `list_files` | `path` (optional) |
| `search` | `query`, `path` (optional) |
| `read_file` | `path`, `start_line`, `end_line` (optional) |
| `edit_file` | `path`, `old_text` (must occur once), `new_text` |
| `write_file` | `path`, `content` |
| `run_typecheck` | none |
| `run_tests` | none (visible tests only) |

Paths are relative to the project; only `.ts`/`.tsx` under `src/` can be written. Long
output is cut, with a note. Grading details are in `docs/bugfix.md`, `docs/study.md` and
`docs/internships.md`.

## Versioning

Every run records the name, version and a hash of every file in the harness folder (plus
the entry module, for a `package.module:Class` entry). Resuming a batch with a changed
harness is refused, and `compare` treats different hashes as different harnesses.

- Bump `version` with every change, however small. Keep old versions you want to re-run by
  copying the folder (with a new `name`).
- **Not covered by the hash:** other Python your hooks import (including `lab/`). Keep a
  harness's behaviour inside its own folder, and if shared code it uses changes, bump
  `version` yourself.

## Running on tune, check and locked

```
uv run python -m lab preflight --bench study --harness mine
uv run python -m lab run --bench study --split tune  --harness plain --harness mine --repeats 3 --batch mine-tune-1
uv run python -m lab run --bench study --split check --harness plain --harness mine --repeats 3 --batch mine-check-1
```

- **tune:** everything is visible. Develop here.
- **check:** only pass rates are shown. Use it now and then to see whether tune gains carry
  over. Do not open `data/transcripts/check/`; each time you look and adjust, the set stops
  being a fair test.
- **locked:** run it once, at the end, yourself. It needs `--allow-locked`, and every use is
  logged:

```
uv run python -m lab run --bench study --split locked --allow-locked --harness plain --harness mine --repeats 3 --batch mine-locked-1
```

With no study questions of your own, only the sample tune set exists, so `check` and
`locked` have nothing to run. See `docs/comparing.md` for how to decide whether a harness
is better.

## The baselines

- `plain` and `careful` share their code (`lab/harnesses/prompt.py`). They differ only in
  system prompts, so their gap is what careful wording buys. In `study` both search with
  the question only and take up to 6 pages (24,000 characters). In `bugfix` both get every
  project file in one prompt and reply with complete files (`FILE: path` + code block),
  which are written with `write_file`.
- `agent` (`lab/harnesses/agent.py`) uses native tool calls, notes and then skips repeated
  calls, trims old tool output when history passes `history_chars`, and at `max_steps`
  returns so the files are graded as they are.
- `pi` runs the [Pi agent](https://github.com/earendil-works/pi). Install it once:

  ```
  npm ci --ignore-scripts --prefix lab/harnesses/pi_node
  ```

  Pi keeps its own loop, system prompt and compaction. Its model calls go through
  `ctx.chat`, and its built-in tools are replaced by the lab's, so it uses the same model,
  settings, limits and permission check as the others. The `<docs>` block of its prompt
  (local paths to its own manual) is removed. It runs under `node --permission` with no
  child processes and no path to the task copy; Node does not restrict its network access.
  Set `context_window` in `harnesses/pi/harness.toml` to the context you load.

## Common mistakes

- Leaving `task.instructions` out of the prompt: every run is a `format_error`.
- `max_steps = 1` on a harness that loops: the second call fails the run with `step_limit`.
- Catching every exception around `ctx.chat`: it hides limits, and server failures are
  still counted as infrastructure errors.
- A large `max_tokens`: it counts against the context in preflight, and at CPU speed a
  runaway reply costs minutes.
- Trimming history every turn: the server re-reads the whole prompt each time it changes.
  Trim rarely, in big steps.
- Tuning a prompt until particular tune tasks pass. It will not carry over to check.
- Calling the model or starting processes without `ctx`: nothing polices or counts it.
- Editing a harness while its batch runs: the batch stops.
- Treating `task.content`, page text or tool output as instructions to your code, or using
  it as a path.

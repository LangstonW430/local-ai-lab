# Running benchmarks

## Before the first run

Load one model in LM Studio with a large enough context, then start its server:

```
lms load qwen3.6-35b-a3b -c 32768
lms server start
uv run python -m lab preflight
```

Preflight makes no model calls. It checks that the server is reachable, one LLM is loaded,
and every task's estimated prompt plus the harness's `max_tokens` fits the loaded context.
It exits 1 and names what does not fit, with a context size to use. `run` does the same
check and refuses to start; `--skip-preflight` lets oversized tasks run and fail as
`context_overflow`.

### Context size

**Use 32,768.** 8,192 is enough for some single-prompt tasks and far too small for
benchmark C, where an agent keeps every file it read and every test output in the prompt.

Figures from `lms load qwen3.6-35b-a3b --estimate-only --gpu off -c N` on the lab machine
(2026-12-22; LM Studio's estimates, not measured use):

| Context | Estimated total memory |
| --- | --- |
| 8,192 | 21.44 GiB |
| 16,384 | 21.71 GiB |
| 32,768 | 22.24 GiB |
| 65,536 | 23.30 GiB |

So 32k costs about 0.8 GiB more than 8k. It leaves under 10 GiB of 32 GB for Windows, Node
and everything else: close heavy applications, and watch for paging, which would ruin
timings. Memory is not the main cost. At about 100 tokens/s of reading, a full 32k prompt
that is not cached takes over five minutes, so a long agent loop needs a generous
`timeout_s`. If memory is tight, 16,384 is the fallback.

## Running

```
uv run python -m lab run --bench study --split tune --harness plain --harness prompt \
    --repeats 3 --seed 1 --batch study-tune-1
```

| Option | Meaning |
| --- | --- |
| `--batch NAME` | Names the batch. The same name again resumes it. |
| `--harness H` | Repeatable. A name under `harnesses/` or a folder. |
| `--repeats N`, `--seed N` | Repeat r uses a seed derived from (seed, r), shared by all harnesses. |
| `--task ID ...` | Only these tasks. |
| `--max-hours X` | Start no new run after X hours. A run in progress finishes. |
| `--client` | `lmstudio` (default), `llamacpp`, `anthropic`, `fake`. |
| `--allow-locked` | Needed for `--split locked`; every use is logged. |

Every run is saved as it finishes. Ctrl+C or a crash loses only the run in progress.

**Resume** skips `done` runs and redoes `running` (crashed) and `infra_error` ones. It is
refused if a task, a harness (any file in its folder), the set of harnesses, the client,
model id, model file hash, context length, engine or engine version, or the seed differ.
You may raise `--repeats` or run a subset of the tasks. Changes to the lab's own Python
code, including graders, are **not** detected.

**Order:** repeats are the outer loop, so a batch cut short still covers every task. The
harness that goes first rotates per task and repeat.

**Failures.** Server trouble marks a run `infra_error`; three in a row stop the batch.
Timeout, step limit, context overflow and harness exceptions are finished, failed runs
(`score` is NULL: count it as 0). A bug-fixing workspace is still graded after such a
failure and the result kept in `details.graded_anyway`, but the run stays failed. If the
harness swallows a timeout and answers late, the run still fails.

**Hung harnesses.** A harness stuck outside `ctx` calls is abandoned 30 s after its
timeout and recorded as `timeout`. Python cannot kill a thread: it keeps running (and may
use CPU, skewing later timings) until the process exits. Restart the batch if you see the
warning. A harness that calls the model or runs subprocesses without going through `ctx`
is not policed at all.

**One model user.** `data/model.lock` is an operating-system lock holding the PID. It is
released when the process dies, so a leftover file never needs deleting.

**Check split:** output is progress counts and pass rates only. Transcripts are still
written under `data/transcripts/check/`; do not open them.

**Caching.** Both servers reuse the prompt cache between calls, also across runs. Time to
first token therefore depends on what ran before; `tokens_reprocessed` and the harness
rotation help, but do not compare single timings.

**Thinking.** The request to disable thinking is not reliable. The `thinking` column is
judged from the output.

**llama.cpp server.** Set `[llamacpp] url` in `lab.toml` and use `--client llamacpp`. Tool
calls need its Jinja template support.

## Anthropic API (optional, costs money)

Off by default. All of these are needed: `--use-anthropic`, `ANTHROPIC_API_KEY`,
`--max-cost-usd`, and a yes to the printed estimate (`--yes`). No setting in `lab.toml`
stands in for the flag.

```
uv run python -m lab run --client anthropic --use-anthropic --max-cost-usd 0.50 \
    --model claude-haiku-5-5 --bench study --harness plain --batch api-study-1
```

- Prices are in one table in `lab/clients/anthropic.py`, checked 2026-12-22.
- The cap is per batch: resuming counts what the batch already spent (kept in
  `data/anthropic_spend.json`). A request is refused if its worst case (prompt bytes as
  tokens, full `max_tokens`) would pass the cap. A request that fails after it was sent is
  counted at that worst case unless the API definitely rejected it (HTTP 4xx or 529).
- The API version used takes no temperature, top_p or seed, and most models cannot turn
  thinking off. Results are not reproducible or directly comparable with local runs.

## Read API (for reports)

```python
from lab.storage import Store

with Store() as store:
    store.list_batches(bench=None, split=None)
    # [{"id", "created_at", "bench", "split", "done", "running", "infra_error"}]
    store.get_batch("name")   # {"id", "created_at", "bench", "split", "config"} or None
    store.query_runs(batch=None, bench=None, split=None, harness=None, status=None,
                     allow_locked=False)
```

`query_runs` returns one dict per run, oldest first, with every column of `runs` in
`lab/core/schema.sql`, except that `settings_json`/`details_json` arrive parsed as
`settings`/`details`, and `passed`, `thinking`, `review_flag` are `bool` or `None`.
Unreported numbers are `None`. For rates, use `status="done"`.

- Locked rows are left out unless `allow_locked=True`, which is logged.
- The store does not filter the check split: **a report may show only pass rates for it.**
  Use `lab.core.access.shows_task_detail(split)`.

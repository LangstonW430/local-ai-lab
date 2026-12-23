"""Run a batch: plan, resume, execute one run at a time, save each as it finishes."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from lab.core.access import require_access, shows_task_detail
from lab.core.config import lab_root, transcript_path
from lab.core.context import HarnessContext, LimitReached, Transcript
from lab.core.harness import HarnessConfig, create_harness, load_config
from lab.core.types import (
    Bench,
    ChatRequest,
    ClientError,
    ClientTimeout,
    ContextOverflow,
    ErrorType,
    ModelClient,
    ServerInfo,
    Task,
)
from lab.runner.lock import model_lock
from lab.runner.preflight import check_fit, check_server, describe
from lab.tools.sandbox import SandboxError
from lab.storage import Store

MAX_CONSECUTIVE_INFRA = 3
HANG_GRACE_S = 30.0
_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?\Z")
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
# Recorded when a batch starts; resuming with a different value is refused.
_FIXED = ("client", "seed", "model_id", "model_file_hash", "context_length", "engine", "engine_version")


class BatchError(ValueError):
    pass


@dataclass
class BatchSpec:
    batch: str
    bench: str
    split: str
    harnesses: list[str]  # names or folders
    repeats: int = 1
    seed: int = 0
    task_ids: list[str] | None = None
    max_hours: float | None = None
    allow_locked: bool = False
    skip_preflight: bool = False


@dataclass(frozen=True)
class Planned:
    task: Task
    config: HarnessConfig
    repeat: int

    @property
    def key(self) -> tuple[str, str, str, int]:
        return (self.task.id, self.config.name, self.config.version, self.repeat)


@dataclass
class Summary:
    planned: int = 0
    skipped_done: int = 0
    ran: int = 0
    infra_errors: int = 0
    stopped: str | None = None  # why the batch ended early
    passed: dict[str, list[int]] = field(default_factory=dict)  # harness -> [passed, done]

    @property
    def exit_code(self) -> int:
        time_up = self.stopped is not None and self.stopped.startswith("--max-hours")
        return 1 if self.infra_errors or (self.stopped and not time_up) else 0


def printable(text: str, limit: int = 300) -> str:
    """Server messages and task text are untrusted: no control sequences on screen."""
    return "".join(c if c.isprintable() else " " for c in str(text))[:limit]


def derive_seed(seed: int, repeat: int) -> int:
    """Same for every task and harness, so harnesses are compared on equal seeds."""
    digest = hashlib.sha256(f"{seed}:{repeat}".encode()).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


def plan_runs(tasks: list[Task], configs: list[HarnessConfig], repeats: int) -> list[Planned]:
    """Repeats outermost, so a batch cut short still covers every task. The harness that
    goes first rotates with each task and repeat, spreading cache and drift effects."""
    plan = []
    for repeat in range(repeats):
        for index, task in enumerate(tasks):
            shift = (index + repeat) % len(configs)
            plan += [Planned(task, config, repeat) for config in configs[shift:] + configs[:shift]]
    return plan


def check_name(name: str) -> str:
    if not _NAME.match(name) or name.split(".")[0].lower() in _RESERVED:
        raise BatchError(f"batch name {name!r}: use letters, digits, '.', '_' and '-' (max 64)")
    return name


def run_file_name(planned: Planned) -> str:
    """Unique and safe as a file name, on a case-insensitive file system too."""
    raw = f"{planned.task.id}__{planned.config.name}-{planned.config.version}"
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", raw)[:80]
    tag = hashlib.sha256(raw.encode()).hexdigest()[:8]
    return f"{safe}-{tag}__r{planned.repeat}"


def load_configs(names: list[str], bench: str) -> list[HarnessConfig]:
    configs = [load_config(name) for name in names]
    for config in configs:
        if bench not in config.benches:
            raise BatchError(f"harness {config.name} does not support benchmark {bench}")
    if len({c.name for c in configs}) != len(configs):
        raise BatchError("harness names must be different within a batch")
    return configs


def select_tasks(bench: Bench, split: str, task_ids: list[str] | None) -> list[Task]:
    if task_ids and split == "check":
        # A pass rate over a hand-picked subset is a per-task result.
        raise BatchError("the check split runs as a whole; --task is not allowed")
    tasks = bench.load_tasks(split)
    if task_ids:
        unknown = set(task_ids) - {t.id for t in tasks}
        if unknown:
            raise BatchError(f"no such task in {split}: {', '.join(sorted(unknown))}")
        tasks = [t for t in tasks if t.id in set(task_ids)]
    if not tasks:
        raise BatchError(f"no tasks in {bench.id}/{split}")
    return tasks


class _Guard:
    """Sits between HarnessContext and the client, so that an infrastructure failure the
    harness swallows still counts, and an abandoned harness cannot keep calling."""

    def __init__(self, client: ModelClient):
        self.client = client
        self.name = client.name
        self.failure: ClientError | None = None
        self.closed = False

    def server_info(self) -> ServerInfo:
        return self.client.server_info()

    def chat(self, request: ChatRequest, timeout_s: float):
        if self.closed:
            raise LimitReached(ErrorType.TIMEOUT)
        try:
            return self.client.chat(request, timeout_s=timeout_s)
        except (ContextOverflow, ClientTimeout):
            raise
        except ClientError as exc:
            self.failure = exc
            raise
        except Exception as exc:  # a client bug is not the harness's fault
            self.failure = ClientError(f"client failed: {exc!r}")
            raise self.failure from exc


@dataclass
class _Outcome:
    status: str
    fields: dict[str, Any]
    budget_exhausted: bool = False


def _run_harness(config: HarnessConfig, ctx: HarnessContext, wait_s: float) -> tuple[bool, Any, BaseException | None]:
    """(hung, result, exception). A thread cannot be killed: a harness that hangs outside
    ctx calls is abandoned and keeps running until the process exits."""
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["result"] = create_harness(config).run(ctx)
        except BaseException as exc:
            box["error"] = exc

    thread = threading.Thread(target=target, name=f"harness-{config.name}", daemon=True)
    thread.start()
    deadline = time.monotonic() + wait_s
    while thread.is_alive() and time.monotonic() < deadline:
        thread.join(0.2)  # short joins keep Ctrl+C working
    return thread.is_alive(), box.get("result"), box.get("error")


def execute_run(
    bench: Bench,
    planned: Planned,
    client: ModelClient,
    seed: int,
    transcript_file: Path,
    hang_grace_s: float = HANG_GRACE_S,
) -> _Outcome:
    """One attempt. Never raises for anything the harness, model or grader does."""
    task, config = planned.task, planned.config
    guard = _Guard(client)
    ctx: HarnessContext | None = None
    manager = None
    elapsed = 0.0
    try:
        transcript = Transcript(transcript_file)
        manager = bench.open_attempt(task)
        attempt = manager.__enter__()
        ctx = HarnessContext(
            task=task, config=config, client=guard, transcript=transcript, seed=seed,
            tools=attempt.tools, workspace=attempt.workspace, resources=attempt.resources,
        )
        hung, result, error = _run_harness(config, ctx, config.timeout_s + hang_grace_s)
        elapsed = time.monotonic() - ctx.started
        guard.closed = True
        if isinstance(error, KeyboardInterrupt):
            raise error

        if guard.failure is not None:
            from lab.clients.anthropic import BudgetExceeded

            return _Outcome(
                "infra_error",
                {**_measured(ctx, elapsed), "details": {"infra": str(guard.failure)[:2000]}},
                budget_exhausted=isinstance(guard.failure, BudgetExceeded),
            )

        if isinstance(error, SandboxError):
            # A tool call found the lab itself broken; that says nothing about the model.
            raise error

        failure: str | None = None
        details: dict[str, Any] = {}
        answer = None
        if hung:
            failure, details["hung"] = ErrorType.TIMEOUT, True
        elif isinstance(error, LimitReached):
            failure = error.error_type
        elif isinstance(error, ContextOverflow):
            failure, details["message"] = ErrorType.CONTEXT_OVERFLOW, str(error)[:2000]
        elif error is not None:
            failure = ErrorType.HARNESS_ERROR
            details["traceback"] = "".join(traceback.format_exception(error))[-4000:]
        else:
            try:
                answer = result.answer
                if answer is not None and not isinstance(answer, str):
                    raise TypeError("HarnessResult.answer must be a string or None")
            except (AttributeError, TypeError) as exc:
                failure, details["traceback"] = ErrorType.HARNESS_ERROR, repr(exc)
        if failure is None and elapsed > config.timeout_s:
            failure = ErrorType.TIMEOUT  # the harness swallowed the limit

        if failure is None:
            grade = attempt.grade(answer)
            fields = {
                "passed": grade.passed, "score": grade.score, "error_type": grade.error_type,
                "review_flag": grade.review_flag,
            }
            details = grade.details
        else:
            # A limit or crash is a fail whatever the workspace holds. It is still graded
            # (unless the harness may still be writing to it) so the details show how far
            # the model got.
            if attempt.workspace is not None and not hung:
                grade = attempt.grade(None)
                details["graded_anyway"] = {"passed": grade.passed, "error_type": grade.error_type,
                                            "details": grade.details}
            fields = {"passed": False, "score": None, "error_type": failure, "review_flag": False}
        fields.update(_measured(ctx, elapsed), details=details)
        transcript.write("result", passed=fields["passed"], error_type=fields["error_type"])
        return _Outcome("done", fields)
    except Exception:
        # Opening the attempt or grading broke: the lab's fault, so retry it later.
        guard.closed = True
        fields = _measured(ctx, elapsed) if ctx is not None else {}
        return _Outcome("infra_error", {**fields, "details": {"infra": traceback.format_exc()[-4000:]}})
    finally:
        guard.closed = True
        if manager is not None:
            try:
                manager.__exit__(None, None, None)
            except Exception:
                pass  # leftover temporary files must not cost us the result


def _measured(ctx: HarnessContext, elapsed: float) -> dict[str, Any]:
    return {**ctx.metrics.as_dict(), "total_time_s": elapsed}


@contextlib.contextmanager
def _muted():
    """For the check split, nothing a harness or grader prints may reach the screen."""
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        yield


def _relative(path: Path) -> str:
    try:
        return path.relative_to(lab_root()).as_posix()
    except ValueError:
        return str(path)


def run_batch(
    spec: BatchSpec,
    bench: Bench,
    client: ModelClient,
    store: Store,
    out: Callable[[str], None] = print,
    hang_grace_s: float = HANG_GRACE_S,
) -> Summary:
    check_name(spec.batch)
    require_access(spec.split, allow_locked=spec.allow_locked, action="run", note=f"batch {spec.batch}")
    if spec.repeats < 1:
        raise BatchError("--repeats must be at least 1")
    configs = load_configs(spec.harnesses, spec.bench)
    with model_lock():
        return _run_locked(spec, bench, client, store, configs, out, hang_grace_s)


def _identity(spec: BatchSpec, client: ModelClient, store: Store, info: ServerInfo, out) -> dict[str, Any]:
    file_hash = None
    if info.model_path:
        try:
            file_hash = store.model_hash(
                info.model_path, lambda p: out(f"hashing {p.name} (first time only, a few minutes)...")
            )
        except OSError as exc:
            out(f"warning: cannot hash the model file: {printable(exc)}")
    return {
        "client": client.name, "seed": spec.seed, "model_id": info.model_id, "model_file_hash": file_hash,
        "context_length": info.context_length, "engine": info.engine, "engine_version": info.engine_version,
    }


def _check_resume(old: dict, new: dict, spec: BatchSpec) -> None:
    changed = []
    for key in _FIXED:
        if old.get(key) != new[key]:
            changed.append(f"{key}: {old.get(key)!r} -> {new[key]!r}")
    if old["bench"] != spec.bench or old["split"] != spec.split:
        changed.append(f"bench/split: {old['bench']}/{old['split']} -> {spec.bench}/{spec.split}")
    for name in sorted(set(old["harnesses"]) | set(new["harnesses"])):
        if old["harnesses"].get(name) != new["harnesses"].get(name):
            changed.append(f"harness {name} was added, removed or edited")
    shared = set(old["tasks"]) & set(new["tasks"])
    edited = [t for t in shared if old["tasks"][t] != new["tasks"][t]]
    if edited:
        changed.append(f"{len(edited)} task(s) were edited")
    if set(new["tasks"]) - set(old["tasks"]):
        changed.append("new tasks would be added to the batch")
    if changed:
        raise BatchError("cannot resume this batch, use a new --batch name. Changed:\n  "
                         + "\n  ".join(printable(c) for c in changed))


def _run_locked(spec, bench, client, store, configs, out, hang_grace_s) -> Summary:
    started = time.monotonic()
    tasks = select_tasks(bench, spec.split, spec.task_ids)
    report = check_server(client)
    if not report.problems:
        check_fit(report, bench, tasks, configs)
    if report.problems or (report.misfits and not spec.skip_preflight):
        raise BatchError("preflight failed\n" + describe(report, spec.split))
    info = report.info

    identity = _identity(spec, client, store, info, out)
    config = {
        **identity, "bench": spec.bench, "split": spec.split, "repeats": spec.repeats,
        "harnesses": {c.name: [c.version, c.content_hash] for c in configs},
        "tasks": {t.id: t.fingerprint for t in tasks},
    }
    existing = store.get_batch(spec.batch)
    if existing:
        _check_resume(existing["config"], config, spec)
        # Keep the record of everything the batch has ever covered.
        config["tasks"] = {**existing["config"]["tasks"], **config["tasks"]}
        config["repeats"] = max(spec.repeats, existing["config"]["repeats"])
    store.save_batch(spec.batch, spec.bench, spec.split, config)

    plan = plan_runs(tasks, configs, spec.repeats)
    done = store.done_keys(spec.batch)
    todo = [p for p in plan if p.key not in done]
    detail = shows_task_detail(spec.split)
    summary = Summary(planned=len(plan), skipped_done=len(plan) - len(todo))
    out(f"batch {spec.batch}: {len(plan)} runs planned, {summary.skipped_done} already done")

    consecutive = 0
    for number, planned in enumerate(todo, 1):
        if spec.max_hours is not None and time.monotonic() - started >= spec.max_hours * 3600:
            summary.stopped = f"--max-hours reached; {len(todo) - number + 1} runs left. Re-run to continue."
            break
        seed = derive_seed(spec.seed, planned.repeat)
        current = client.server_info()
        if current.reachable and current.model_id is not None and (
            current.model_id != info.model_id or current.context_length != info.context_length
        ):
            summary.stopped = "the loaded model or context length changed during the batch"
            break
        if load_config(planned.config.directory).content_hash != planned.config.content_hash:
            summary.stopped = "a harness was edited during the batch"
            break

        path = transcript_path(spec.split, spec.batch, run_file_name(planned))
        run_id = store.start_run(
            batch_id=spec.batch, task_id=planned.task.id, task_hash=planned.task.fingerprint,
            bench=spec.bench, split=spec.split, harness=planned.config.name,
            harness_version=planned.config.version, harness_hash=planned.config.content_hash,
            repeat=planned.repeat, seed=seed, client=client.name, model_id=info.model_id,
            model_file_hash=identity["model_file_hash"], engine=info.engine,
            engine_version=info.engine_version, context_length=info.context_length,
            settings_json=_settings_json(planned.config), transcript_path=_relative(path),
        )
        if not current.reachable or current.model_id is None:
            outcome = _Outcome("infra_error", {"details": {"infra": current.detail}})
        else:
            with contextlib.nullcontext() if detail else _muted():
                outcome = execute_run(bench, planned, client, seed, path, hang_grace_s)
        store.finish_run(run_id, outcome.status, **outcome.fields)

        summary.ran += 1
        label = f"[{number}/{len(todo)}]"
        if detail:
            label += f" {planned.task.id} {planned.config.name} r{planned.repeat}"
        if outcome.status == "infra_error":
            summary.infra_errors += 1
            consecutive += 1
            lines = outcome.fields["details"]["infra"].strip().splitlines() or [""]
            why = f": {printable(lines[-1])}" if detail else ""
            out(f"{label} infrastructure error{why} (will be retried on resume)")
        else:
            consecutive = 0
            tally = summary.passed.setdefault(planned.config.name, [0, 0])
            tally[0] += bool(outcome.fields["passed"])
            tally[1] += 1
            if detail:
                verdict = "PASS" if outcome.fields["passed"] else f"FAIL ({outcome.fields['error_type']})"
                out(f"{label} {verdict} {outcome.fields['total_time_s']:.0f}s")
                if outcome.fields["details"].get("hung"):
                    out("  warning: the harness hung outside model calls and was abandoned; "
                        "it may slow later runs until this process exits")
            else:
                out(f"{label} finished")
        if outcome.budget_exhausted:
            summary.stopped = "the cost cap would be exceeded"
            break
        if consecutive >= MAX_CONSECUTIVE_INFRA:
            summary.stopped = f"{consecutive} infrastructure errors in a row"
            break

    _print_summary(spec, store, configs, summary, out)
    return summary


def _settings_json(config: HarnessConfig) -> str:
    return json.dumps({
        "max_steps": config.max_steps, "timeout_s": config.timeout_s, "max_tokens": config.max_tokens,
        "temperature": config.temperature, "top_p": config.top_p, "thinking_requested": config.thinking,
        "tools": None if config.tools is None else list(config.tools), "options": config.options,
    }, sort_keys=True, default=str)


def _print_summary(spec, store: Store, configs, summary: Summary, out) -> None:
    """Pass rates over the whole batch, including runs finished in earlier sessions."""
    rows = store.query_runs(batch=spec.batch, status="done", allow_locked=spec.split == "locked")
    if summary.stopped:
        out(f"stopped: {summary.stopped}")
    for config in configs:
        mine = [r for r in rows if r["harness"] == config.name]
        passed = sum(bool(r["passed"]) for r in mine)
        rate = f"{passed / len(mine):.0%}" if mine else "n/a"
        out(f"{config.name}: pass rate {rate} ({passed}/{len(mine)} finished runs)")

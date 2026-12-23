"""Will every planned run fit the loaded context? Checked before spending hours."""

from __future__ import annotations

from dataclasses import dataclass

from lab.core.harness import HarnessConfig
from lab.core.types import Bench, ModelClient, ServerInfo, Task

SIZES = (4096, 8192, 16384, 24576, 32768, 49152, 65536, 98304, 131072)


@dataclass(frozen=True)
class Misfit:
    task_id: str
    harness: str
    need: int


@dataclass
class Report:
    info: ServerInfo
    problems: list[str]
    misfits: list[Misfit]
    largest_need: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems and not self.misfits


def recommend_context(need: int) -> int:
    return next((size for size in SIZES if size >= need), need)


def check_server(client: ModelClient) -> Report:
    info = client.server_info()
    report = Report(info, [], [])
    if not info.reachable:
        report.problems.append(f"server not reachable: {info.detail}")
    elif info.model_id is None:
        report.problems.append(f"no usable model: {info.detail}")
    elif info.context_length is None:
        report.problems.append("the server does not report the loaded context length")
    return report


def check_fit(report: Report, bench: Bench, tasks: list[Task], configs: list[HarnessConfig]) -> None:
    for task in tasks:
        prompt = bench.estimate_prompt_tokens(task)
        for config in configs:
            need = prompt + config.max_tokens
            report.largest_need = max(report.largest_need, need)
            if report.info.context_length is not None and need > report.info.context_length:
                report.misfits.append(Misfit(task.id, config.name, need))


def describe(report: Report, split: str) -> str:
    from lab.runner.batch import printable  # batch imports this module

    info = report.info
    lines = [f"client {info.client}: model {printable(info.model_id)}, loaded context {info.context_length}, "
             f"engine {printable(info.engine or 'unknown')} {printable(info.engine_version or '')}".rstrip()]
    lines += [f"  PROBLEM: {printable(p, 600)}" for p in report.problems]
    if report.misfits:
        lines.append(f"  PROBLEM: {len(report.misfits)} task/harness pairs do not fit the loaded context")
        if split != "check":
            for m in report.misfits:
                lines.append(f"    {m.task_id} with {m.harness}: needs about {m.need} tokens")
        lines.append(f"  Reload the model with a context of at least {recommend_context(report.largest_need)} "
                     f"(largest need about {report.largest_need}).")
    if report.ok:
        lines.append(f"  OK. Largest need about {report.largest_need} tokens.")
    return "\n".join(lines)

"""The only door between a harness and the model: limits, accounting, transcript.

A harness calls ctx.chat() and ctx.call_tool(). Because both go through here, a
harness cannot skip a limit or forget to count tokens.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Callable

from lab.core.types import (
    ChatRequest,
    ChatResponse,
    ClientTimeout,
    ErrorType,
    Message,
    ModelClient,
    Task,
    ToolBox,
    ToolCall,
    ToolResult,
    ToolSpec,
)


class LimitReached(Exception):
    def __init__(self, error_type: str):
        super().__init__(error_type)
        self.error_type = error_type


def detect_thinking(response: ChatResponse) -> bool:
    """Judge from the output, not from what we asked for."""
    if (response.usage.reasoning_tokens or 0) > 0:
        return True
    if response.reasoning and response.reasoning.strip():
        return True
    # A closing tag alone happens when the chat template opens <think> itself.
    return bool(re.search(r"<think>\s*\S[\s\S]*?</think>|^[\s\S]*\S[\s\S]*</think>", response.content)) and not bool(
        re.match(r"\s*<think>\s*</think>", response.content)
    )


def strip_thinking(text: str) -> str:
    # Not a regex: "<think>" repeated without a closing tag would take quadratic time.
    kept, position = [], 0
    while (start := text.find("<think>", position)) >= 0 and (end := text.find("</think>", start + 7)) >= 0:
        kept.append(text[position:start])
        position = end + 8
    text = "".join(kept) + text[position:]
    if "</think>" in text:
        text = text.split("</think>")[-1]
    return text.strip()


def clean_text(text: str) -> str:
    """Valid UTF-8 whatever the model sent: a split surrogate pair is rejoined and a lone
    surrogate becomes U+FFFD. Lone surrogates cannot be written to the database or a file."""
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def clean(value: Any) -> Any:
    """clean_text on every string in a JSON-like value."""
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def _clean_call(call: ToolCall) -> ToolCall:
    return ToolCall(clean_text(call.id), clean_text(call.name), clean(call.arguments),
                    clean_text(call.raw_arguments))


def _clean_response(response: ChatResponse) -> ChatResponse:
    text = {name: clean_text(value) for name in ("content", "reasoning", "finish_reason", "model")
            if isinstance(value := getattr(response, name), str)}
    return replace(response, tool_calls=tuple(map(_clean_call, response.tool_calls)), **text)


class TranscriptError(Exception):
    """The transcript could not be written. The lab's fault, never a result."""


class Metrics:
    """Totals over every model call in a run. A total is None if ANY call left it out."""

    def __init__(self) -> None:
        self.steps = 0
        self.ttft_s: float | None = None
        self.thinking: bool | None = None
        self.tokens_read: int | None = 0
        self.tokens_written: int | None = 0
        self.tokens_reprocessed: int | None = 0
        self.cost_usd: float | None = None
        self._previous_context: int | None = None

    @staticmethod
    def _add(total: int | None, value: int | None) -> int | None:
        return None if total is None or value is None else total + value

    def record(self, response: ChatResponse) -> None:
        usage = response.usage
        if self.steps == 0:
            self.ttft_s = response.ttft_s
        else:
            # Reprocessed = tokens the engine evaluated again although an earlier
            # call of this run had already processed them.
            reprocessed = None
            if None not in (usage.prompt_tokens, usage.cached_prompt_tokens, self._previous_context):
                evaluated = usage.prompt_tokens - usage.cached_prompt_tokens
                new = max(0, usage.prompt_tokens - self._previous_context)
                reprocessed = max(0, evaluated - new)
            self.tokens_reprocessed = self._add(self.tokens_reprocessed, reprocessed)
        self.steps += 1
        self.tokens_read = self._add(self.tokens_read, usage.prompt_tokens)
        self.tokens_written = self._add(self.tokens_written, usage.completion_tokens)
        self._previous_context = self._add(usage.prompt_tokens, usage.completion_tokens)
        self.thinking = bool(self.thinking) or detect_thinking(response)
        if response.cost_usd is not None:
            self.cost_usd = (self.cost_usd or 0.0) + response.cost_usd

    def as_dict(self) -> dict[str, Any]:
        no_calls = self.steps == 0
        return {
            "steps": self.steps,
            "ttft_s": self.ttft_s,
            "thinking": self.thinking,
            "tokens_read": None if no_calls else self.tokens_read,
            "tokens_written": None if no_calls else self.tokens_written,
            "tokens_reprocessed": None if no_calls else self.tokens_reprocessed,
            "cost_usd": self.cost_usd,
        }


class Transcript:
    """Append-only JSON lines. Written as we go so a crash still leaves evidence."""

    def __init__(self, path: Path | None):
        self.path = path
        self.failure: OSError | None = None  # stays set even if a harness swallows the error
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")

    def write(self, kind: str, **data: Any) -> None:
        if self.path is None:
            return
        line = json.dumps({"t": time.time(), "kind": kind, **data}, ensure_ascii=False, default=str)
        try:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(clean_text(line) + "\n")
        except OSError as exc:
            self.failure = exc
            raise TranscriptError(f"cannot write the transcript: {exc}") from exc


class HarnessContext:
    def __init__(
        self,
        *,
        task: Task,
        config: Any,  # lab.core.harness.HarnessConfig
        client: ModelClient,
        transcript: Transcript,
        seed: int | None,
        tools: ToolBox | None = None,
        workspace: Path | None = None,
        resources: dict[str, Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.task = task
        self.config = config
        self.seed = seed
        self.workspace = workspace
        self.resources = resources or {}
        self.metrics = Metrics()
        self.transcript = transcript
        self._client = client
        self._tools = tools
        self._clock = clock
        self.started = clock()

    # -- limits
    def time_left(self) -> float:
        return self.config.timeout_s - (self._clock() - self.started)

    def check_limits(self) -> None:
        if self.time_left() <= 0:
            raise LimitReached(ErrorType.TIMEOUT)

    # -- model
    def chat(self, messages: list[Message], tools: bool | tuple[ToolSpec, ...] = False) -> ChatResponse:
        """One model call. tools=True offers every tool the harness config allows."""
        self.check_limits()
        if self.metrics.steps >= self.config.max_steps:
            raise LimitReached(ErrorType.STEP_LIMIT)
        specs = self.tool_specs() if tools is True else (tools or ())
        request = ChatRequest(
            messages=tuple(messages),
            tools=specs,
            temperature=self.config.temperature,
            top_p=self.config.top_p,
            max_tokens=self.config.max_tokens,
            seed=self.seed,
            thinking=self.config.thinking,
        )
        self.transcript.write(
            "request", messages=[asdict(m) for m in request.messages], tools=[s.name for s in specs]
        )
        try:
            response = self._client.chat(request, timeout_s=self.time_left())
        except ClientTimeout:
            raise LimitReached(ErrorType.TIMEOUT) from None
        response = _clean_response(response)  # where model output enters the lab
        self.metrics.record(response)
        self.transcript.write("response", **asdict(response))
        self.check_limits()
        return response

    # -- tools
    def tool_specs(self) -> tuple[ToolSpec, ...]:
        if self._tools is None:
            return ()
        specs = self._tools.specs()
        if self.config.tools is None:
            return specs
        return tuple(s for s in specs if s.name in self.config.tools)

    def call_tool(self, call: ToolCall) -> ToolResult:
        self.check_limits()
        call = _clean_call(call)  # a harness may have decoded these from model text itself
        if self._tools is None or call.name not in {s.name for s in self.tool_specs()}:
            result = ToolResult(False, f"Tool not available: {call.name}", denied=True)
        else:
            result = self._tools.execute(call)
        self.transcript.write("tool", call=asdict(call), result=asdict(result))
        return result

    def log(self, event: str, **data: Any) -> None:
        self.transcript.write("log", event=event, **data)

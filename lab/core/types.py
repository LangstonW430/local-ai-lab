"""Shared interfaces. Everything else codes against this file.

Only the lead changes it. See docs/architecture.md for the contracts in prose.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ContextManager, Protocol, runtime_checkable

SPLITS = ("tune", "check", "locked")


class ErrorType:
    """Why a finished run did not pass. None (not a member) means it passed."""

    WRONG_ANSWER = "wrong_answer"
    FORMAT_ERROR = "format_error"
    TYPE_ERROR = "type_error"
    TESTS_FAILED = "tests_failed"
    TAMPERED = "tampered"
    NO_CHANGE = "no_change"
    TIMEOUT = "timeout"
    STEP_LIMIT = "step_limit"
    CONTEXT_OVERFLOW = "context_overflow"
    HARNESS_ERROR = "harness_error"


# ---------------------------------------------------------------- model I/O


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema object


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] | None  # None when the model sent unparseable JSON
    raw_arguments: str = ""


@dataclass(frozen=True)
class Message:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None


@dataclass(frozen=True)
class ChatRequest:
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...] = ()
    temperature: float = 0.0
    top_p: float | None = None
    max_tokens: int = 1024
    seed: int | None = None
    thinking: bool | None = None  # what we ASK for; never proof of what happened


@dataclass(frozen=True)
class Usage:
    """Unreported values stay None. Never estimate here."""

    prompt_tokens: int | None = None  # whole prompt sent, cached or not
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    cached_prompt_tokens: int | None = None  # served from the engine's cache


@dataclass(frozen=True)
class ChatResponse:
    content: str
    reasoning: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    finish_reason: str | None = None
    usage: Usage = Usage()
    ttft_s: float | None = None
    duration_s: float = 0.0
    model: str | None = None
    cost_usd: float | None = None


@dataclass(frozen=True)
class ServerInfo:
    client: str  # "lmstudio" | "llamacpp" | "anthropic" | "fake"
    reachable: bool
    model_id: str | None = None  # the LOADED model, None if none is loaded
    context_length: int | None = None  # the LOADED context, not the model maximum
    engine: str | None = None
    engine_version: str | None = None
    model_path: str | None = None  # local GGUF file, used for the cached hash
    detail: str = ""  # human-readable reason when something is missing


class ClientError(Exception):
    """Infrastructure failure. The runner retries the run later; it is not a result."""


class ContextOverflow(Exception):
    """The request did not fit the loaded context. This IS a result."""


class ClientTimeout(Exception):
    """The call passed the deadline it was given. This IS a result."""


@runtime_checkable
class ModelClient(Protocol):
    name: str

    def server_info(self) -> ServerInfo: ...

    def chat(self, request: ChatRequest, timeout_s: float) -> ChatResponse:
        """Raise ClientError, ContextOverflow or ClientTimeout. Stream if the API
        allows it, so ttft_s can be measured and the deadline enforced."""
        ...


# ---------------------------------------------------------------- tools


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    output: str
    denied: bool = False  # the permission check refused the call


@runtime_checkable
class ToolBox(Protocol):
    def specs(self) -> tuple[ToolSpec, ...]: ...

    def execute(self, call: ToolCall) -> ToolResult:
        """Never raises for bad model input. Every call passes one permission check."""
        ...


# ---------------------------------------------------------------- tasks and grading


@dataclass(frozen=True)
class Task:
    """What a harness is allowed to see. NEVER put gold answers in here."""

    id: str  # neutral: must not hint at the answer
    bench: str  # "internships" | "study" | "bugfix"
    split: str
    instructions: str  # the task's output contract, the same for every harness
    content: str  # the posting / question / bug report. UNTRUSTED TEXT.
    difficulty: str | None = None
    fingerprint: str = ""  # sha256 over everything that defines the task, gold included


@dataclass(frozen=True)
class GradeResult:
    passed: bool
    score: float | None = None  # 0..1, or None when the bench only does pass/fail
    error_type: str | None = None
    review_flag: bool = False  # ambiguous: a human should look
    details: dict[str, Any] = field(default_factory=dict)  # never shown for check/locked


class Attempt(Protocol):
    """One try at one task. Created per run, destroyed afterwards."""

    tools: ToolBox | None
    workspace: Path | None  # outside the repo, for benches that edit files
    resources: dict[str, Any]  # bench-specific read-only helpers, e.g. a corpus

    def grade(self, answer: str | None) -> GradeResult:
        """Called after the harness has finished. Only now may hidden data be used."""
        ...


class Bench(Protocol):
    id: str

    def load_tasks(self, split: str) -> list[Task]: ...

    def open_attempt(self, task: Task) -> ContextManager[Attempt]: ...

    def estimate_prompt_tokens(self, task: Task) -> int:
        """Rough upper bound of the context a run needs, for preflight."""
        ...


# ---------------------------------------------------------------- harnesses


@dataclass(frozen=True)
class HarnessResult:
    answer: str | None = None  # None for benches graded from the workspace


class Harness(Protocol):
    def run(self, ctx: Any) -> HarnessResult:  # ctx: lab.core.context.HarnessContext
        ...

"""Optional paid client. Off unless every gate in build_anthropic() passes.

References (read 2026-12-22):
  https://platform.claude.com/docs/en/models/overview            (model ids)
  https://platform.claude.com/docs/en/about-claude/pricing       (prices)
  https://platform.claude.com/docs/en/build-with-claude/streaming
  https://platform.claude.com/docs/en/build-with-claude/thinking/reference/configuration
  https://platform.claude.com/docs/en/api/migration-2026-10-21

Under API version 2026-10-21 there are no temperature, top_p or seed parameters, so those
harness settings are NOT applied here and runs are not reproducible. Several models cannot
turn thinking off.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

from lab.clients.transport import exchange
from lab.core.types import (
    ChatRequest,
    ChatResponse,
    ClientError,
    ContextOverflow,
    ServerInfo,
    ToolCall,
    Usage,
)

API_VERSION = "2026-10-21"
PRICES_CHECKED = "2026-12-22"
LONG_PROMPT = 100_000


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float
    context: int = 1_000_000
    can_disable_thinking: bool = False
    long_input: float | None = None  # above LONG_PROMPT prompt tokens
    long_output: float | None = None
    long_cache_read: float | None = None
    long_cache_write: float | None = None

    def rates(self, prompt_tokens: int) -> tuple[float, float, float, float]:
        if self.long_input is not None and prompt_tokens > LONG_PROMPT:
            return self.long_input, self.long_output, self.long_cache_read, self.long_cache_write
        return self.input, self.output, self.cache_read, self.cache_write


PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125, can_disable_thinking=True,
                              long_input=0.50, long_output=2.50, long_cache_read=0.05, long_cache_write=0.625),
    "claude-sonnet-5-6": Price(2.0, 10.0, 0.10, 2.50),
    "claude-opus-5-6": Price(4.0, 20.0, 0.20, 5.0),
    "claude-fable-5-2": Price(8.0, 40.0, 0.20, 10.0),
}
DEFAULT_MODEL = "claude-haiku-5-5"


class BudgetExceeded(ClientError):
    """The next request could cost more than what is left of --max-cost-usd."""


def cost_of(price: Price, *, uncached: int, cache_read: int, cache_write: int, output: int) -> float:
    rate_in, rate_out, rate_read, rate_write = price.rates(uncached + cache_read + cache_write)
    return (uncached * rate_in + output * rate_out + cache_read * rate_read + cache_write * rate_write) / 1e6


def worst_case_cost(price: Price, prompt_bound: int, max_tokens: int) -> float:
    rate_in, rate_out, _, rate_write = price.rates(prompt_bound)
    return (prompt_bound * max(rate_in, rate_write) + max_tokens * rate_out) / 1e6


class AnthropicClient:
    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
        max_cost_usd: float,
        model: str = DEFAULT_MODEL,
        url: str = "https://api.anthropic.com",
    ):
        if model not in PRICES:
            raise ValueError(f"no price on file for {model!r}; known: {', '.join(PRICES)}")
        if not max_cost_usd > 0 or max_cost_usd == float("inf"):
            raise ValueError("--max-cost-usd must be a positive number")
        parts = urlsplit(url)
        if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("the API key is only sent over https")
        self.model = model
        self.price = PRICES[model]
        self.url = url.rstrip("/")
        self.max_cost_usd = max_cost_usd
        self.spent_usd = 0.0
        self._key = api_key
        # Thinking and tool_use blocks must go back exactly as they came.
        self._blocks: dict[str, list[dict]] = {}

    def server_info(self) -> ServerInfo:
        # No network call: asking would need the key and tells us nothing that varies.
        return ServerInfo(
            client=self.name, reachable=True, model_id=self.model,
            context_length=self.price.context, engine="anthropic-api", engine_version=API_VERSION,
        )

    def build_body(self, request: ChatRequest) -> dict[str, Any]:
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        messages: list[dict[str, Any]] = []
        for message in request.messages:
            if message.role == "system":
                continue
            if message.role == "tool":
                block = {"type": "tool_result", "tool_use_id": message.tool_call_id, "content": message.content}
                last = messages[-1] if messages else None
                if last and last["role"] == "user" and isinstance(last["content"], list):
                    last["content"].append(block)
                else:
                    messages.append({"role": "user", "content": [block]})
            elif message.role == "assistant" and message.tool_calls:
                blocks = self._blocks.get(message.tool_calls[0].id)
                if blocks is None:
                    blocks = [{"type": "text", "text": message.content}] if message.content else []
                    blocks += [
                        {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments or {}}
                        for c in message.tool_calls
                    ]
                messages.append({"role": "assistant", "content": blocks})
            else:
                messages.append({"role": message.role, "content": message.content})
        body: dict[str, Any] = {
            "model": self.model, "max_tokens": request.max_tokens, "messages": messages, "stream": True,
        }
        if system:
            body["system"] = system
        if request.tools:
            body["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in request.tools
            ]
        if request.thinking is True:
            body["thinking"] = {"type": "adaptive", "display": "summarized"}
        elif request.thinking is False and self.price.can_disable_thinking:
            body["thinking"] = {"type": "disabled"}
        return body

    def chat(self, request: ChatRequest, timeout_s: float) -> ChatResponse:
        payload = json.dumps(self.build_body(request)).encode("utf-8")
        # A token is at least one byte, so the byte count bounds the prompt. The extra
        # covers the tool-use system prompt the API adds.
        worst = worst_case_cost(self.price, len(payload) + 1000, request.max_tokens)
        if self.spent_usd + worst > self.max_cost_usd:
            raise BudgetExceeded(
                f"refused: spent ${self.spent_usd:.4f}, this request could cost ${worst:.4f}, "
                f"cap ${self.max_cost_usd:.4f}"
            )
        state = _Stream()
        try:
            self._send(payload, timeout_s, state)
        except ContextOverflow:
            raise
        except Exception:
            if state.sent and not state.rejected:
                self.spent_usd += worst  # billed amount unknown: assume the most
            raise
        usage, cost = self._usage(state)
        self.spent_usd += worst if cost is None else cost
        if state.stop_reason == "model_context_window_exceeded":
            raise ContextOverflow("model_context_window_exceeded")
        return self._response(state, usage, cost)

    def _send(self, payload: bytes, timeout_s: float, state: "_Stream") -> None:
        headers = {
            "content-type": "application/json",
            "x-api-key": self._key,
            "anthropic-version": API_VERSION,
        }
        with exchange("POST", f"{self.url}/v1/messages", timeout_s=timeout_s, body=payload, headers=headers) as ex:
            state.sent, state.started = True, ex.started
            if ex.status != 200:
                state.rejected = True  # refused requests are not billed
                text = ex.read_body().decode("utf-8", errors="replace").replace(self._key, "[key]")
                if ex.status in (400, 413) and ("prompt is too long" in text or "context window" in text
                                                 or "request_too_large" in text):
                    raise ContextOverflow(f"HTTP {ex.status}: {text[:300]}")
                raise ClientError(f"HTTP {ex.status}: {text[:300]}")
            for data in ex.events():
                try:
                    event = json.loads(data)
                    state.add(event)
                except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                    raise ClientError("malformed stream event from the API") from None
                if event.get("type") == "message_stop":
                    break
            state.duration = time.monotonic() - ex.started
        if not state.complete:
            raise ClientError("stream ended before the response was complete")

    def _usage(self, state: "_Stream") -> tuple[Usage, float | None]:
        raw = state.usage
        uncached, output = raw.get("input_tokens"), raw.get("output_tokens")
        if not isinstance(uncached, int) or not isinstance(output, int):
            return Usage(), None
        read = raw.get("cache_read_input_tokens") or 0
        write = raw.get("cache_creation_input_tokens") or 0
        details = raw.get("output_tokens_details")
        thinking = details.get("thinking_tokens") if isinstance(details, dict) else None
        cached = raw.get("cache_read_input_tokens")
        cost = cost_of(self.price, uncached=uncached, cache_read=read, cache_write=write, output=output)
        return Usage(uncached + read + write, output, thinking, cached), cost

    def _response(self, state: "_Stream", usage: Usage, cost: float | None) -> ChatResponse:
        blocks = [state.blocks[i] for i in sorted(state.blocks)]
        text, thought, calls = [], [], []
        for block in blocks:
            if block["type"] == "text":
                text.append(block.get("text", ""))
            elif block["type"] == "thinking":
                thought.append(block.get("thinking", ""))
            elif block["type"] == "tool_use":
                raw = block.pop("_json", "")
                try:
                    arguments = json.loads(raw) if raw else block.get("input", {})
                except (ValueError, RecursionError):
                    arguments = None
                if not isinstance(arguments, dict):
                    arguments = None
                block["input"] = arguments or {}
                calls.append(ToolCall(str(block.get("id", "")), str(block.get("name", "")), arguments, raw))
        for call in calls:
            self._blocks[call.id] = blocks
        reasoning = "".join(thought) or None
        # Omitted thinking still happened: a thinking block is the evidence.
        if reasoning is None and any(b["type"] in ("thinking", "redacted_thinking") for b in blocks):
            reasoning = "[thinking omitted by the API]"
        return ChatResponse(
            content="".join(text), reasoning=reasoning, tool_calls=tuple(calls),
            finish_reason=state.stop_reason, usage=usage, ttft_s=state.ttft,
            duration_s=state.duration, model=state.model, cost_usd=cost,
        )


class _Stream:
    def __init__(self) -> None:
        self.sent = self.rejected = self.complete = False
        self.started = self.duration = 0.0
        self.ttft: float | None = None
        self.model: str | None = None
        self.stop_reason: str | None = None
        self.usage: dict[str, Any] = {}
        self.blocks: dict[int, dict] = {}

    def add(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "message_start":
            self.model = event["message"].get("model")
            self.usage.update(event["message"].get("usage") or {})
        elif kind == "content_block_start":
            self.blocks[event["index"]] = dict(event["content_block"])
        elif kind == "content_block_delta":
            block, delta = self.blocks[event["index"]], event["delta"]
            if self.ttft is None:
                self.ttft = time.monotonic() - self.started
            if delta["type"] == "text_delta":
                block["text"] = block.get("text", "") + delta["text"]
            elif delta["type"] == "thinking_delta":
                block["thinking"] = block.get("thinking", "") + delta["thinking"]
            elif delta["type"] == "signature_delta":
                block["signature"] = block.get("signature", "") + delta["signature"]
            elif delta["type"] == "input_json_delta":
                block["_json"] = block.get("_json", "") + delta["partial_json"]
        elif kind == "message_delta":
            self.stop_reason = event["delta"].get("stop_reason") or self.stop_reason
            self.usage.update({k: v for k, v in (event.get("usage") or {}).items() if v is not None})
        elif kind == "message_stop":
            self.complete = True
        elif kind == "error":
            raise ClientError(f"API stream error: {json.dumps(event.get('error'))[:300]}")


def estimate_cost(model: str, calls: list[tuple[int, int, int]]) -> tuple[float, float]:
    """calls: (prompt tokens bound, max_tokens, max_steps) per planned run.

    Returns (one model call per run, every run using every step)."""
    price = PRICES[model]
    one = sum(worst_case_cost(price, prompt, out) for prompt, out, _ in calls)
    most = sum(worst_case_cost(price, prompt, out) * steps for prompt, out, steps in calls)
    return one, most


def build_anthropic(
    settings: dict[str, Any],
    *,
    use_flag: bool,
    max_cost_usd: float | None,
    model: str | None = None,
) -> AnthropicClient:
    """Enforce the gates. The fourth gate (estimate and confirmation) is confirm_cost()."""
    table = settings.get("anthropic", {})
    if not (use_flag or table.get("enabled") is True):
        raise PermissionError("the Anthropic API is off; it needs --use-anthropic or [anthropic] enabled = true")
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise PermissionError("the Anthropic API needs ANTHROPIC_API_KEY")
    if max_cost_usd is None:
        raise PermissionError("the Anthropic API needs a hard cap: --max-cost-usd")
    return AnthropicClient(
        api_key=key,
        max_cost_usd=max_cost_usd,
        model=model or table.get("model") or DEFAULT_MODEL,
        url=table.get("url") or "https://api.anthropic.com",
    )


def confirm_cost(
    client: AnthropicClient,
    calls: list[tuple[int, int, int]],
    *,
    yes: bool,
    ask: Callable[[str], str] | None = None,
) -> None:
    one, most = estimate_cost(client.model, calls)
    print(f"Anthropic API, model {client.model}, prices checked {PRICES_CHECKED}.")
    print(f"  {len(calls)} runs. Estimate with one call per run: ${one:.4f}")
    print(f"  Estimate if every run uses every step:  ${most:.4f}")
    print(f"  Hard cap: ${client.max_cost_usd:.4f}. Requests that could pass it are refused.")
    if yes:
        return
    try:
        answer = (ask or input)("Spend real money? Type yes to continue: ")
    except EOFError:
        answer = ""
    if answer.strip().lower() != "yes":
        raise PermissionError("not confirmed; nothing was sent")

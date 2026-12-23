"""The OpenAI-style streaming chat API shared by LM Studio and llama.cpp server.

References (read 2026-12-22):
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md
    (timings.cache_n / prompt_n / predicted_n, usage.prompt_tokens_details.cached_tokens,
     reasoning_content, chat_template_kwargs, reasoning_effort)
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/server-common.cpp
    (exceed_context_size_error)
  https://lmstudio.ai/docs/developer/openai-compat/chat-completions  (seed, sampling)
  https://lmstudio.ai/docs/developer/openai-compat/tools             (streamed tool calls)
  https://lmstudio.ai/docs/developer/api-changelog        (stream_options.include_usage)
  https://lmstudio.ai/changelog/lmstudio-v0.4.8                      (reasoning_effort)

Everything the server sends is untrusted: types are checked before use.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from lab.clients.transport import exchange
from lab.core.types import (
    ChatRequest,
    ChatResponse,
    ClientError,
    ClientTimeout,
    ContextOverflow,
    Message,
    ToolCall,
    Usage,
)

_OVERFLOW = re.compile(
    r"exceed_context_size|context[ _](size|length|window)|tokens to keep|n_ctx|"
    r"prompt is too long|maximum context",
    re.IGNORECASE,
)
# Running out of memory often mentions the context too. That is the machine, not the model.
_RESOURCE_FAILURE = re.compile(r"alloc|out\s*of\s*(device\s*)?memory|OutOfDeviceMemory|failed to create", re.IGNORECASE)
_LOAD_FAILURE = re.compile(r"fail\w* to load|error loading|no models? loaded|unloaded", re.IGNORECASE)


def classify_error(status: int, text: str) -> Exception:
    """Context overflow is a result; everything else is infrastructure.

    A ClientError with `server_reply` set is one that the request itself may have caused
    (the model's earlier output is part of the request): the runner gives up on a run that
    keeps getting it from a healthy server. 200 is an error event inside a stream."""
    short = f"HTTP {status}: {text[:500]}"
    if _RESOURCE_FAILURE.search(text):
        return ClientError(short)
    if status in (200, 400, 413, 500) and _OVERFLOW.search(text) and not _LOAD_FAILURE.search(text):
        return ContextOverflow(short)
    error = ClientError(short)
    if status in (200, 400, 500) and not _LOAD_FAILURE.search(text):
        error.server_reply = status
    return error


def parse_arguments(raw: str) -> dict[str, Any] | None:
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def message_to_wire(message: Message) -> dict[str, Any]:
    wire: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        wire["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                # Unparseable arguments are not echoed back: chat templates parse them.
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(call.arguments if call.arguments is not None else {}),
                },
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id is not None:
        wire["tool_call_id"] = message.tool_call_id
    return wire


def request_body(request: ChatRequest, model: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "messages": [message_to_wire(m) for m in request.messages],
        "temperature": request.temperature,
        "max_tokens": request.max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if request.top_p is not None:
        body["top_p"] = request.top_p
    if request.seed is not None:
        body["seed"] = request.seed
    if request.tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {"name": t.name, "description": t.description, "parameters": t.parameters},
            }
            for t in request.tools
        ]
    if request.thinking is not None:
        # A request only. Whether the model thought is judged from its output.
        body["chat_template_kwargs"] = {"enable_thinking": request.thinking}
        if request.thinking is False:
            body["reasoning_effort"] = "none"
    return body


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def parse_usage(usage: dict[str, Any], timings: dict[str, Any]) -> Usage:
    prompt = _int(usage.get("prompt_tokens"))
    completion = _int(usage.get("completion_tokens"))
    cached = _int(_dict(usage.get("prompt_tokens_details")).get("cached_tokens"))
    reasoning = _int(_dict(usage.get("completion_tokens_details")).get("reasoning_tokens"))
    if reasoning is None:
        reasoning = _int(usage.get("reasoning_tokens"))
    # llama.cpp: prompt_n evaluated + cache_n reused = the whole prompt.
    if cached is None:
        cached = _int(timings.get("cache_n"))
    if prompt is None and None not in (_int(timings.get("prompt_n")), _int(timings.get("cache_n"))):
        prompt = timings["prompt_n"] + timings["cache_n"]
    if completion is None:
        completion = _int(timings.get("predicted_n"))
    return Usage(prompt, completion, reasoning, cached)


class _Accumulator:
    def __init__(self) -> None:
        self.content: list[str] = []
        self.reasoning: list[str] = []
        self.calls: dict[int, dict[str, str]] = {}
        self.finish_reason: str | None = None
        self.usage: dict[str, Any] = {}
        self.timings: dict[str, Any] = {}
        self.model: str | None = None
        self.first_token_at: float | None = None
        self.done = False

    def add(self, chunk: dict[str, Any]) -> None:
        if isinstance(chunk.get("model"), str):
            self.model = chunk["model"]
        if isinstance(chunk.get("usage"), dict):
            self.usage = chunk["usage"]
        if isinstance(chunk.get("timings"), dict):
            self.timings = chunk["timings"]
        choices = chunk.get("choices")
        if not isinstance(choices, list) or not choices:
            return
        choice = _dict(choices[0])
        if isinstance(choice.get("finish_reason"), str):
            self.finish_reason = choice["finish_reason"]
        delta = _dict(choice.get("delta"))
        got = False
        if isinstance(delta.get("content"), str) and delta["content"]:
            self.content.append(delta["content"])
            got = True
        thought = delta.get("reasoning_content") or delta.get("reasoning")
        if isinstance(thought, str) and thought:
            self.reasoning.append(thought)
            got = True
        fragments = delta.get("tool_calls")
        for fragment in fragments if isinstance(fragments, list) else []:
            fragment = _dict(fragment)
            index = _int(fragment.get("index"))
            if index is None:
                index = len(self.calls) if fragment.get("id") else max(self.calls, default=0)
            call = self.calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
            function = _dict(fragment.get("function"))
            if isinstance(fragment.get("id"), str) and fragment["id"]:
                call["id"] = fragment["id"]
            if isinstance(function.get("name"), str) and function["name"]:
                call["name"] = function["name"]
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                call["arguments"] += arguments
            elif isinstance(arguments, dict):
                call["arguments"] = json.dumps(arguments)
            got = True
        if got and self.first_token_at is None:
            self.first_token_at = time.monotonic()

    def tool_calls(self, prefix: str) -> tuple[ToolCall, ...]:
        return tuple(
            ToolCall(
                id=call["id"] or f"call_{prefix}_{index}",
                name=call["name"],
                arguments=parse_arguments(call["arguments"]),
                raw_arguments=call["arguments"],
            )
            for index, call in sorted(self.calls.items())
        )


def stream_chat(url: str, body: dict[str, Any], timeout_s: float) -> ChatResponse:
    deadline = time.monotonic() + timeout_s
    try:
        return _stream_once(url, body, timeout_s)
    except ClientError as exc:
        # Some models reject reasoning_effort. Drop it and ask again, once.
        if "reasoning_effort" in body and str(exc).startswith("HTTP 400") and "reasoning" in str(exc).lower():
            trimmed = {k: v for k, v in body.items() if k != "reasoning_effort"}
            return _stream_once(url, trimmed, deadline - time.monotonic())
        raise


def _stream_once(url: str, body: dict[str, Any], timeout_s: float) -> ChatResponse:
    payload = json.dumps(body).encode("utf-8")
    state = _Accumulator()
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    try:
        return _read_stream(url, payload, headers, timeout_s, state)
    except ClientTimeout as exc:
        # Tells the runner a slow model from a server that sends nothing at all.
        exc.received = state.first_token_at is not None
        raise


def _read_stream(url: str, payload: bytes, headers: dict[str, str], timeout_s: float,
                 state: _Accumulator) -> ChatResponse:
    with exchange("POST", url, timeout_s=timeout_s, body=payload, headers=headers) as ex:
        if ex.status != 200:
            raise classify_error(ex.status, ex.read_body().decode("utf-8", errors="replace"))
        for data in ex.events():
            if data == "[DONE]":
                state.done = True
                break
            try:
                chunk = json.loads(data)
            except (ValueError, RecursionError):
                raise ClientError(f"server sent a malformed stream chunk: {data[:200]}") from None
            if not isinstance(chunk, dict):
                continue
            if chunk.get("error"):
                raise classify_error(ex.status, json.dumps(chunk["error"]))
            state.add(chunk)
        duration = time.monotonic() - ex.started
        started = ex.started
    if not state.done and state.finish_reason is None:
        raise ClientError("stream ended before the response was complete")
    return ChatResponse(
        content="".join(state.content),
        reasoning="".join(state.reasoning) or None,
        tool_calls=state.tool_calls(f"{int(started * 1000)}"),
        finish_reason=state.finish_reason,
        usage=parse_usage(state.usage, state.timings),
        ttft_s=None if state.first_token_at is None else state.first_token_at - started,
        duration_s=duration,
        model=state.model,
    )

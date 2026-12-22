"""Scripted model for tests and for building without the real one."""

from __future__ import annotations

from typing import Callable, Iterable

from lab.core.types import ChatRequest, ChatResponse, ServerInfo, Usage

Scripted = ChatResponse | str | Exception


class FakeClient:
    name = "fake"

    def __init__(
        self,
        script: Iterable[Scripted] | Callable[[ChatRequest], Scripted] = (),
        context_length: int = 32768,
    ):
        self._script = script if callable(script) else None
        self._queue = [] if callable(script) else list(script)
        self.context_length = context_length
        self.requests: list[ChatRequest] = []

    def server_info(self) -> ServerInfo:
        return ServerInfo(
            client=self.name,
            reachable=True,
            model_id="fake-model",
            context_length=self.context_length,
            engine="fake",
            engine_version="1",
        )

    def chat(self, request: ChatRequest, timeout_s: float) -> ChatResponse:
        self.requests.append(request)
        if self._script is not None:
            item = self._script(request)
        elif self._queue:
            item = self._queue.pop(0)
        else:
            item = "{}"
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            return ChatResponse(
                content=item,
                finish_reason="stop",
                usage=Usage(prompt_tokens=sum(len(m.content) for m in request.messages) // 4,
                            completion_tokens=len(item) // 4),
                ttft_s=0.001,
                duration_s=0.002,
                model="fake-model",
            )
        return item

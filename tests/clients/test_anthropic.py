"""Against a local fake server only. Nothing here can reach the real API."""

import pytest

from fake_server import FakeServer, Reply
from lab.clients.anthropic import (
    API_VERSION,
    AnthropicClient,
    BudgetExceeded,
    build_anthropic,
    confirm_cost,
)
from lab.core.types import ChatRequest, ClientError, ContextOverflow, Message, ToolSpec

MESSAGES = ("POST", "/v1/messages")


def stream(*blocks_events, stop="end_turn", usage=None):
    start = {"type": "message_start", "message": {
        "model": "claude-haiku-5-5",
        "usage": usage or {"input_tokens": 100, "output_tokens": 1, "cache_read_input_tokens": 20}}}
    return Reply(events=[start, *blocks_events,
                         {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 50}},
                         {"type": "message_stop"}])


def block(index, start, *deltas):
    return [{"type": "content_block_start", "index": index, "content_block": start},
            *({"type": "content_block_delta", "index": index, "delta": d} for d in deltas),
            {"type": "content_block_stop", "index": index}]


TOOL_TURN = stream(
    *block(0, {"type": "thinking", "thinking": "", "signature": ""},
           {"type": "signature_delta", "signature": "sig"}),
    *block(1, {"type": "tool_use", "id": "t1", "name": "read_file", "input": {}},
           {"type": "input_json_delta", "partial_json": '{"path":'},
           {"type": "input_json_delta", "partial_json": '"a"}'}),
    stop="tool_use",
)
TEXT_TURN = stream(*block(0, {"type": "text", "text": ""}, {"type": "text_delta", "text": "done"}))


def client(server, cap=1.0, **kwargs):
    return AnthropicClient(api_key="test-key", max_cost_usd=cap, url=server.url, **kwargs)


def ask(**kwargs):
    return ChatRequest(messages=(Message("system", "s"), Message("user", "hi")), max_tokens=100, **kwargs)


def test_tool_loop_cost_and_wire_format():
    tools = (ToolSpec("read_file", "read", {"type": "object"}),)
    with FakeServer({MESSAGES: [TOOL_TURN, TEXT_TURN]}) as server:
        c = client(server)
        first = c.chat(ask(tools=tools, thinking=False, temperature=0.7, seed=3), 5)
        history = (Message("user", "hi"), Message("assistant", tool_calls=first.tool_calls),
                   Message("tool", "content", tool_call_id="t1"))
        second = c.chat(ChatRequest(messages=history, tools=tools, max_tokens=100), 5)
    assert first.tool_calls[0].arguments == {"path": "a"}
    assert first.reasoning  # omitted thinking is still detected
    assert second.content == "done"
    assert (first.usage.prompt_tokens, first.usage.completion_tokens, first.usage.cached_prompt_tokens) == (120, 50, 20)
    # Haiku 5.5: 100 * 0.10 + 20 * 0.01 + 50 * 0.50 dollars per million
    assert first.cost_usd == pytest.approx(35.2e-6)
    assert c.spent_usd == pytest.approx(first.cost_usd + second.cost_usd)

    _, _, headers, body = server.requests[0]
    assert headers["anthropic-version"] == API_VERSION and headers["x-api-key"] == "test-key"
    assert body["system"] == "s" and body["thinking"] == {"type": "disabled"}
    assert not {"temperature", "top_p", "seed"} & set(body)
    replayed = server.requests[1][3]["messages"]
    assert replayed[1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig"}
    assert replayed[2]["content"][0]["tool_use_id"] == "t1"


def test_cap_refuses_before_sending():
    with FakeServer({}) as server:
        with pytest.raises(BudgetExceeded):
            client(server, cap=1e-9).chat(ask(), 5)
    assert server.requests == []


def test_failed_stream_counts_the_worst_case():
    half = Reply(events=[{"type": "message_start", "message": {"usage": {"input_tokens": 5}}}])
    with FakeServer({MESSAGES: half}) as server:
        c = client(server)
        with pytest.raises(ClientError):
            c.chat(ask(), 5)
    assert c.spent_usd > 0


def test_errors():
    too_long = Reply(400, body={"error": {"message": "prompt is too long: 2 > 1 maximum"}})
    overloaded = Reply(529, body={"error": {"message": "Overloaded test-key"}})
    with FakeServer({MESSAGES: [too_long, overloaded]}) as server:
        c = client(server)
        with pytest.raises(ContextOverflow):
            c.chat(ask(), 5)
        with pytest.raises(ClientError) as caught:
            c.chat(ask(), 5)
    assert "test-key" not in str(caught.value) and c.spent_usd == 0


def test_every_gate_is_required(monkeypatch):
    on = {"anthropic": {"enabled": True}}
    off = {"anthropic": {"enabled": False}}
    with pytest.raises(PermissionError):
        build_anthropic(off, use_flag=False, max_cost_usd=1)
    with pytest.raises(PermissionError):
        build_anthropic(on, use_flag=False, max_cost_usd=1)  # no key
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    with pytest.raises(PermissionError):
        build_anthropic(off, use_flag=False, max_cost_usd=1)  # key alone is not enough
    with pytest.raises(PermissionError):
        build_anthropic(on, use_flag=False, max_cost_usd=None)
    with pytest.raises(ValueError):
        build_anthropic(on, use_flag=False, max_cost_usd=float("inf"))
    c = build_anthropic(off, use_flag=True, max_cost_usd=1)
    with pytest.raises(PermissionError):
        confirm_cost(c, [(1000, 100, 5)], yes=False, ask=lambda _: "no")
    confirm_cost(c, [(1000, 100, 5)], yes=False, ask=lambda _: "yes")
    confirm_cost(c, [(1000, 100, 5)], yes=True, ask=None)


def test_key_is_not_sent_over_plain_http():
    with pytest.raises(ValueError):
        AnthropicClient(api_key="k", max_cost_usd=1, url="http://example.com")

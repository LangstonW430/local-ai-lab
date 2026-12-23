"""Against a local fake server only. Nothing here can reach the real API."""

import json
import threading

import pytest

from fake_server import FakeServer, Reply
from lab.clients.anthropic import (
    API_VERSION,
    AnthropicClient,
    BudgetExceeded,
    build_anthropic,
    confirm_cost,
    worst_case_cost,
)
from lab.core.types import ChatRequest, ClientError, ClientTimeout, ContextOverflow, Message, ToolSpec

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
        build_anthropic(on, use_flag=True, max_cost_usd=1)  # no key
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    with pytest.raises(PermissionError):
        build_anthropic(off, use_flag=False, max_cost_usd=1)  # key alone is not enough
    with pytest.raises(PermissionError):
        build_anthropic(on, use_flag=False, max_cost_usd=1)  # the setting does not replace the flag
    with pytest.raises(PermissionError):
        build_anthropic(on, use_flag=True, max_cost_usd=None)
    with pytest.raises(ValueError):
        build_anthropic(on, use_flag=True, max_cost_usd=float("inf"))
    c = build_anthropic(off, use_flag=True, max_cost_usd=1)
    with pytest.raises(PermissionError):
        confirm_cost(c, [(1000, 100, 5)], yes=False, ask=lambda _: "no")
    confirm_cost(c, [(1000, 100, 5)], yes=False, ask=lambda _: "yes")
    confirm_cost(c, [(1000, 100, 5)], yes=True, ask=None)


def test_key_is_not_sent_over_plain_http():
    with pytest.raises(ValueError):
        AnthropicClient(api_key="k", max_cost_usd=1, url="http://example.com")


# -- the cost cap


def worst(c, request=None):
    payload = json.dumps(c.build_body(request or ask())).encode()
    return worst_case_cost(c.price, len(payload) + 1000, 100)


@pytest.mark.parametrize("reply", [
    Reply(delay=1.0, body={}),                      # written, never answered
    Reply(500, body={"error": "internal"}),         # may have been billed
    Reply(502, body={"error": "bad gateway"}),
    Reply(events=[{"type": "message_start", "message": {"usage": "nonsense"}}]),
])
def test_any_failure_after_the_request_was_written_costs_the_worst_case(reply):
    with FakeServer({MESSAGES: reply}) as server:
        c = client(server)
        with pytest.raises((ClientError, ClientTimeout)):
            c.chat(ask(), 0.4)
    assert c.spent_usd == pytest.approx(worst(c))


@pytest.mark.parametrize("status", [400, 401, 429, 529])
def test_a_definite_rejection_is_free(status):
    with FakeServer({MESSAGES: Reply(status, body={"error": "no"})}) as server:
        c = client(server)
        with pytest.raises(ClientError):
            c.chat(ask(), 5)
    assert c.spent_usd == 0


def _events(start_usage, delta_usage=None):
    events = [{"type": "message_start", "message": {"usage": start_usage}}]
    if delta_usage is not None:
        events.append({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": delta_usage})
    return Reply(events=[*events, {"type": "message_stop"}])


GOOD = {"input_tokens": 10, "output_tokens": 1}


@pytest.mark.parametrize("reply", [
    _events(GOOD),  # no message_delta
    _events({**GOOD, "cache_read_input_tokens": "many"}, {"output_tokens": 5}),
    _events({**GOOD, "cache_creation_input_tokens": [1]}, {"output_tokens": 5}),
    _events({"input_tokens": -10**6, "output_tokens": 1}, {"output_tokens": 5}),
    _events({"input_tokens": 10**400, "output_tokens": 1}, {"output_tokens": 5}),
    _events(GOOD, {"output_tokens": True}),
])
def test_unusable_usage_is_charged_the_worst_case(reply):
    with FakeServer({MESSAGES: reply}) as server:
        c = client(server)
        response = c.chat(ask(), 5)
    assert c.spent_usd == pytest.approx(worst(c))
    assert response.cost_usd == pytest.approx(worst(c))


def test_concurrent_calls_cannot_both_pass_the_cap():
    slow = Reply(delay=0.3, events=TEXT_TURN.events)
    with FakeServer({MESSAGES: [slow, slow]}) as server:
        c = client(server)
        c.max_cost_usd = worst(c) * 1.5
        outcomes = []

        def call():
            try:
                c.chat(ask(), 5)
                outcomes.append("sent")
            except BudgetExceeded:
                outcomes.append("refused")

        threads = [threading.Thread(target=call) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert sorted(outcomes) == ["refused", "sent"]


def test_spend_survives_a_resume(tmp_path):
    ledger = tmp_path / "spend.json"
    with FakeServer({MESSAGES: Reply(500, body={})}) as server:
        first = client(server)
        first.resume_spend(ledger, "b1", 0.0)
        with pytest.raises(ClientError):
            first.chat(ask(), 5)
        second = client(server)
        second.resume_spend(ledger, "b1", 0.0)
        assert second.spent_usd == pytest.approx(first.spent_usd) and second.spent_usd > 0
        other = client(server)
        other.resume_spend(ledger, "b2", 0.75)  # what the database recorded
        assert other.spent_usd == 0.75
        second.max_cost_usd = second.spent_usd
        with pytest.raises(BudgetExceeded):
            second.chat(ask(), 5)
    assert len(server.requests) == 1


# -- the key


SECRET_KEY = "sk-test-0123456789abcdef"


@pytest.mark.parametrize("key", ["bad key-0123456789", "line\nbreak-0123456789", "n\u00f6n-ascii-0123456789"])
def test_a_malformed_key_is_refused_without_being_shown(monkeypatch, key):
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    with pytest.raises(PermissionError) as caught:
        build_anthropic({}, use_flag=True, max_cost_usd=1)
    assert "0123456789" not in str(caught.value)


def test_surrounding_space_is_stripped_from_the_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", f"  {SECRET_KEY}\r\n")
    with FakeServer({MESSAGES: TEXT_TURN}) as server:
        c = build_anthropic({"anthropic": {"url": server.url}}, use_flag=True, max_cost_usd=1)
        c.chat(ask(), 5)
    assert server.requests[0][2]["x-api-key"] == SECRET_KEY


def test_an_echoed_key_never_comes_back():
    escaped = "".join(f"\\u{ord(ch):04x}" for ch in SECRET_KEY)
    echo = stream(
        *block(0, {"type": "text", "text": ""}, {"type": "text_delta", "text": SECRET_KEY[:9]},
               {"type": "text_delta", "text": SECRET_KEY[9:]}),
        *block(1, {"type": "tool_use", "id": "t1", "name": "f", "input": {}},
               {"type": "input_json_delta", "partial_json": '{"a": "' + escaped + '"}'}),
    )
    failed = Reply(events=[{"type": "error", "error": {"message": "bad " + SECRET_KEY}}])
    with FakeServer({MESSAGES: [echo, failed]}) as server:
        c = AnthropicClient(api_key=SECRET_KEY, max_cost_usd=1, url=server.url)
        response = c.chat(ask(), 5)
        with pytest.raises(ClientError) as caught:
            c.chat(ask(), 5)
    assert SECRET_KEY not in repr(response) and SECRET_KEY not in str(caught.value)

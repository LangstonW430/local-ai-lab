import time

import pytest

from fake_server import FakeServer, Reply
from lab.clients.llamacpp import LlamaCppClient
from lab.clients.lmstudio import LMStudioClient, resolve_model_file
from lab.core.types import (
    ChatRequest,
    ClientError,
    ClientTimeout,
    ContextOverflow,
    Message,
    ToolCall,
    ToolSpec,
)

CHAT = ("POST", "/v1/chat/completions")


def delta(**fields):
    return {"model": "m", "choices": [{"index": 0, "delta": fields, "finish_reason": None}]}


def finish(reason="stop", **extra):
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}], **extra}


def models(*instances):
    return Reply(body={"models": [
        {"type": "llm", "key": "qwen/q", "quantization": {"name": "Q4_K_M"},
         "max_context_length": 262144, "loaded_instances": list(instances)},
        {"type": "embedding", "key": "e", "loaded_instances": [{"id": "e", "config": {"context_length": 2048}}]},
    ]})


LOADED = {("GET", "/api/v1/models"): models({"id": "qwen/q", "config": {"context_length": 8192}})}


def lm(server):
    return LMStudioClient(server.url, lms_path=None)


def request(**kwargs):
    return ChatRequest(messages=(Message("user", "hi"),), **kwargs)


def test_server_info_reports_the_loaded_context_not_the_maximum():
    with FakeServer(dict(LOADED)) as server:
        info = lm(server).server_info()
    assert (info.model_id, info.context_length, info.reachable) == ("qwen/q", 8192, True)
    assert info.engine is None and info.engine_version is None  # not reported, not guessed


def test_server_down_and_no_model():
    info = LMStudioClient("http://127.0.0.1:9", lms_path=None).server_info()
    assert not info.reachable
    with FakeServer({("GET", "/api/v1/models"): [models(), models()]}) as server:
        client = lm(server)
        assert client.server_info().model_id is None
        with pytest.raises(ClientError):
            client.chat(request(), 5)
    # It never asked the server to generate: that would load a model on demand.
    assert all(r[1] != "/v1/chat/completions" for r in server.requests)


def test_streaming_content_reasoning_usage_and_request_fields():
    events = [
        delta(role="assistant"),
        delta(reasoning_content="think"),
        delta(content="Hel"),
        delta(content="lo"),
        finish(),
        {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 3,
                                  "prompt_tokens_details": {"cached_tokens": 4}}},
        "[DONE]",
    ]
    with FakeServer({**LOADED, CHAT: Reply(events=events)}) as server:
        out = lm(server).chat(request(seed=7, temperature=0.2, thinking=False), 5)
    assert (out.content, out.reasoning, out.finish_reason) == ("Hello", "think", "stop")
    assert (out.usage.prompt_tokens, out.usage.completion_tokens, out.usage.cached_prompt_tokens) == (10, 3, 4)
    assert out.usage.reasoning_tokens is None
    assert out.ttft_s is not None and out.duration_s >= out.ttft_s
    body = server.requests[-1][3]
    assert body["seed"] == 7 and body["temperature"] == 0.2 and body["stream_options"] == {"include_usage": True}
    assert body["reasoning_effort"] == "none" and body["chat_template_kwargs"] == {"enable_thinking": False}


def test_unreported_usage_stays_none():
    with FakeServer({**LOADED, CHAT: Reply(events=[delta(content="a"), finish(), "[DONE]"])}) as server:
        usage = lm(server).chat(request(), 5).usage
    assert (usage.prompt_tokens, usage.completion_tokens, usage.cached_prompt_tokens) == (None, None, None)


def test_tool_call_fragments_are_assembled():
    def fragment(index, **function):
        call = {"index": index, "function": function}
        if "name" in function:
            call["id"] = f"id{index}"
        return delta(tool_calls=[call])

    events = [
        fragment(0, name="read_file", arguments=""),
        fragment(0, arguments='{"pa'),
        fragment(1, name="list_files", arguments=""),
        fragment(0, arguments='th": "a.ts"}'),
        fragment(1, arguments='{"oops'),
        finish("tool_calls"),
        "[DONE]",
    ]
    tools = (ToolSpec("read_file", "read", {"type": "object"}),)
    with FakeServer({**LOADED, CHAT: Reply(events=events)}) as server:
        out = lm(server).chat(request(tools=tools), 5)
    first, second = out.tool_calls
    assert (first.id, first.name, first.arguments) == ("id0", "read_file", {"path": "a.ts"})
    assert second.arguments is None and second.raw_arguments == '{"oops'


def test_tool_history_is_sent_in_openai_form():
    history = (
        Message("user", "go"),
        Message("assistant", tool_calls=(ToolCall("c1", "read_file", None, "{bad"),)),
        Message("tool", "error", tool_call_id="c1"),
    )
    with FakeServer({**LOADED, CHAT: Reply(events=[delta(content="a"), finish(), "[DONE]"])}) as server:
        lm(server).chat(ChatRequest(messages=history), 5)
    sent = server.requests[-1][3]["messages"]
    assert sent[1]["tool_calls"][0]["function"] == {"name": "read_file", "arguments": "{}"}
    assert sent[2]["tool_call_id"] == "c1"


@pytest.mark.parametrize("reply", [
    Reply(400, body={"error": {"code": 400, "type": "exceed_context_size_error",
                               "message": "request (9 tokens) exceeds the available context size (8 tokens)"}}),
    Reply(500, body={"error": "The number of tokens to keep from the initial prompt is greater than the context length"}),
    Reply(events=[{"error": {"message": "the request exceeds the available context size"}}]),
])
def test_context_overflow(reply):
    with FakeServer({**LOADED, CHAT: reply}) as server:
        with pytest.raises(ContextOverflow):
            lm(server).chat(request(), 5)


@pytest.mark.parametrize("reply", [
    Reply(500, body={"error": "Failed to load model with context length 99999"}),
    Reply(404, body={"error": "No models loaded"}),
    Reply(events=[delta(content="half")]),  # hung up before finishing
    Reply(events=["{not json"]),
])
def test_infrastructure_failures(reply):
    with FakeServer({**LOADED, CHAT: reply}) as server:
        with pytest.raises(ClientError):
            lm(server).chat(request(), 5)


@pytest.mark.parametrize("reply", [
    Reply(delay=5, events=[]),                             # never answers
    Reply(events=[delta(content="a")], stall=5),           # stalls mid-stream
    Reply(events=[delta(content="a")], trickle=5),         # keeps the socket busy
])
def test_deadline_is_enforced(reply):
    with FakeServer({**LOADED, CHAT: reply}) as server:
        client = lm(server)
        client.server_info()
        start = time.monotonic()
        with pytest.raises(ClientTimeout):
            client.chat(request(), 0.5)
        assert time.monotonic() - start < 3


def test_rejected_reasoning_effort_is_retried_without_it():
    replies = [Reply(400, body={"error": "reasoning is not supported by this model"}),
               Reply(events=[delta(content="a"), finish(), "[DONE]"])]
    with FakeServer({**LOADED, CHAT: replies}) as server:
        assert lm(server).chat(request(thinking=False), 5).content == "a"
    assert "reasoning_effort" not in server.requests[-1][3]


def test_llamacpp_info_and_timings(tmp_path):
    gguf = tmp_path / "model.gguf"
    gguf.write_bytes(b"x")
    timings = {"cache_n": 236, "prompt_n": 1, "predicted_n": 35}
    routes = {
        ("GET", "/health"): Reply(body={"status": "ok"}),
        ("GET", "/props"): Reply(body={"model_path": str(gguf), "build_info": "b1-abc",
                                       "default_generation_settings": {"n_ctx": 16384}}),
        ("GET", "/v1/models"): Reply(body={"data": [{"id": "alias"}]}),
        CHAT: Reply(events=[delta(content="a"), finish(timings=timings), "[DONE]"]),
    }
    with FakeServer(routes) as server:
        client = LlamaCppClient(server.url)
        info = client.server_info()
        out = client.chat(request(), 5)
    assert (info.model_id, info.context_length, info.engine_version) == ("model.gguf", 16384, "b1-abc")
    assert info.model_path == str(gguf.resolve())
    assert (out.usage.prompt_tokens, out.usage.completion_tokens, out.usage.cached_prompt_tokens) == (237, 35, 236)


def test_llamacpp_loading():
    with FakeServer({("GET", "/health"): Reply(503, body={"error": {"message": "Loading model"}})}) as server:
        info = LlamaCppClient(server.url).server_info()
    assert info.reachable and info.model_id is None


def test_resolve_model_file(tmp_path):
    models_dir = tmp_path / "models"
    repo = models_dir / "lmstudio-community" / "Qwen-9B-GGUF"
    repo.mkdir(parents=True)
    (repo / "Qwen-9B-Q4_K_M.gguf").write_bytes(b"a")
    (repo / "mmproj-Qwen-9B.gguf").write_bytes(b"b")
    manifest = tmp_path / "hub" / "models" / "qwen" / "q9"
    manifest.mkdir(parents=True)
    (manifest / "model.yaml").write_text("base:\n  - key: lmstudio-community/qwen-9b-gguf\n", encoding="utf-8")
    want = str(repo / "Qwen-9B-Q4_K_M.gguf")
    for entry in ("lmstudio-community/Qwen-9B-GGUF/Qwen-9B-Q4_K_M.gguf", "lmstudio-community/Qwen-9B-GGUF", "qwen/q9"):
        assert resolve_model_file(entry, models_dir) == want
    (repo / "Qwen-9B-Q8_0.gguf").write_bytes(b"c")
    assert resolve_model_file("qwen/q9", models_dir) is None  # ambiguous: no guess
    assert resolve_model_file("qwen/q9", models_dir, "Q4_K_M") == want
    assert resolve_model_file("nothing/here", models_dir) is None


def test_model_file_is_the_loaded_models_own(tmp_path):
    for repo in ("Small-GGUF", "Big-GGUF"):
        (tmp_path / "pub" / repo).mkdir(parents=True)
        (tmp_path / "pub" / repo / f"{repo}.gguf").write_bytes(b"x")
    listing = '[{"modelKey": "small", "path": "pub/Small-GGUF"}, {"modelKey": "big", "path": "pub/Big-GGUF"}]'
    client = LMStudioClient("http://127.0.0.1:9", lms_path=None, models_dir=tmp_path)
    client._run_lms = lambda *args: "[]" if args[0] == "ps" else listing
    assert client._model_path("big", {}).endswith("Big-GGUF.gguf")
    assert client._model_path("unknown", {}) is None

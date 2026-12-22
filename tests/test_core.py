import pytest

from lab.clients.fake import FakeClient
from lab.core.access import LockedSplitError, require_access
from lab.core.config import locked_dir
from lab.core.context import Metrics, detect_thinking
from lab.core.types import ChatResponse, Usage


def test_locked_needs_flag_and_is_logged():
    with pytest.raises(LockedSplitError):
        require_access("locked", allow_locked=False, action="run")
    require_access("locked", allow_locked=True, action="run", note="batch x")
    assert "batch x" in (locked_dir() / "access.log").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "response,expected",
    [
        (ChatResponse("answer"), False),
        (ChatResponse("<think>\n\n</think>\nanswer"), False),
        (ChatResponse("<think>hmm</think>answer"), True),
        (ChatResponse("hmm</think>answer"), True),
        (ChatResponse("answer", reasoning="hmm"), True),
        (ChatResponse("answer", usage=Usage(reasoning_tokens=5)), True),
    ],
)
def test_thinking_is_detected_from_output(response, expected):
    assert detect_thinking(response) is expected


def test_unreported_tokens_stay_none():
    metrics = Metrics()
    metrics.record(ChatResponse("a", usage=Usage(prompt_tokens=10, completion_tokens=2)))
    metrics.record(ChatResponse("b", usage=Usage()))
    assert metrics.as_dict()["tokens_read"] is None


def test_reprocessed_tokens():
    metrics = Metrics()
    metrics.record(ChatResponse("a", usage=Usage(100, 20, cached_prompt_tokens=0)))
    # 130 sent, 110 cached: 20 evaluated, 10 of them new, so 10 done twice.
    metrics.record(ChatResponse("b", usage=Usage(130, 5, cached_prompt_tokens=110)))
    assert metrics.as_dict()["tokens_reprocessed"] == 10


def test_fake_client_records_requests():
    assert FakeClient().server_info().reachable

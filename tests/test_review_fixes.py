import importlib.util
from pathlib import Path

import pytest

from lab.clients.openai_compat import classify_error
from lab.core.types import ClientError, ContextOverflow


@pytest.mark.parametrize("status,text", [
    (500, "failed to create context with n_ctx = 32768"),
    (500, "unable to allocate memory for context size 32768"),
    (503, "out of memory while allocating KV cache for context length"),
    (500, "vk::Device::allocateMemory: ErrorOutOfDeviceMemory (n_ctx=32768)"),
])
def test_running_out_of_memory_is_not_the_models_failure(status, text):
    error = classify_error(status, text)
    assert isinstance(error, ClientError) and not hasattr(error, "server_reply")


def test_a_real_overflow_is_still_a_result():
    assert isinstance(classify_error(400, "the request exceeds the available context size"), ContextOverflow)


spec = importlib.util.spec_from_file_location("attribution", Path(__file__).parents[1] / "scripts" / "attribution.py")
attribution = importlib.util.module_from_spec(spec)
spec.loader.exec_module(attribution)


def test_people_and_prose_survive_the_commit_hook():
    message = ("Subject\n\nLines that say Generated with Claude Code are stripped.\n"
               "Co-authored-by: Claude Dupont <claude.dupont@example.com>\n")
    assert attribution.strip(message) == message
    assert attribution.strip("S\n\nCo-Authored-By: Claude <x@example.com>\n") == "S\n"
    assert not attribution.IDENTITY.search("Claude Dupont")

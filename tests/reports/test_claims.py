"""When a comparison may claim anything."""

import pytest

from fakes import Bench
from lab.clients.fake import FakeClient
from lab.core.types import ChatResponse, ClientError
from lab.reports.compare import compare, verdict
from lab.reports.data import ReportError
from test_reports import TASKS, batch, harnesses, passing, report, sampled, versus  # noqa: F401


def flaky(failing):
    """Passes everything except these tasks, where the server errors."""
    return FakeClient(lambda r: ClientError("down") if int(r.messages[-1].content.split()[-1]) in failing else "yes")


def test_no_verdict_with_missing_runs_unless_forced(harnesses):
    seen = []

    def second_repeat_of_two_tasks_errors(request):
        number = int(request.messages[-1].content.split()[-1])
        seen.append(number)
        return ClientError("down") if number in (3, 7) and seen.count(number) == 2 else "yes"

    batch("a", [harnesses["base"]], passing(*range(10)), repeats=2)
    batch("b", [harnesses["new"]], FakeClient(second_repeat_of_two_tasks_errors), repeats=2)
    with pytest.raises(ReportError, match="missing"):
        versus("a", "b")
    forced = versus("a", "b", force=True)
    assert "INCOMPLETE" in forced and "verdict: FORCED ON INCOMPLETE DATA" in forced
    assert "INCOMPLETE" in report("b")


def test_an_incomplete_pair_is_not_a_noise_measurement(sampled):
    batch("a", [sampled["base"]], passing(0), seed=1)
    batch("aa", [sampled["base"]], flaky({3}), seed=2)
    batch("b", [sampled["new"]], passing(0))
    assert "NOISE UNMEASURED" in versus("a", "b")


def test_check_compare_needs_both_batches_complete(harnesses):
    batch("c", [harnesses["base"]], passing(0), split="check")
    batch("d", [harnesses["new"]], flaky({3}), split="check")
    for options in ({}, {"force": True}):
        with pytest.raises(ReportError, match="planned"):
            versus("c", "d", **options)
    text = report("d")
    assert "hidden" in text and "%" not in text


def test_no_gain_on_few_tasks():
    from lab.reports.compare import Noise

    noise = Noise(0.0, 1, 3, "x", False)
    assert verdict(0.67, (0.3, 1.0), noise, 3, 2, 0).startswith("INCONCLUSIVE")
    assert verdict(0.9, (0.7, 1.0), noise, 7, 7, 0).startswith("INCONCLUSIVE")
    assert verdict(0.5, (0.2, 0.8), noise, 8, 4, 0).startswith("INCONCLUSIVE")  # sign test p = 0.125
    assert verdict(0.75, (0.5, 1.0), noise, 8, 6, 0).startswith("GAIN")
    assert verdict(-0.75, (-1.0, -0.5), noise, 8, 0, 6).startswith("LOSS")


def test_sampled_replay_with_the_same_seed_is_not_a_noise_measurement(sampled):
    batch("a", [sampled["base"]], passing(0))
    batch("aa", [sampled["base"]], passing(0))
    batch("b", [sampled["new"]], passing(*range(10)))
    text = versus("a", "b")
    assert "NOISE UNMEASURED" in text and "same seed" in text
    assert "same seed" in versus("a", "b", noise_specs=["a", "aa"])
    batch("other", [sampled["base"]], passing(0), seed=9)
    assert "A/A gap 0.0" in versus("a", "b")


@pytest.mark.parametrize("seed", [0, 9])
def test_identical_pair_at_temperature_zero_is_deterministic(harnesses, seed):
    batch("a", [harnesses["base"]], passing(0))
    batch("aa", [harnesses["base"]], passing(0), seed=seed)
    batch("b", [harnesses["new"]], passing(*range(10)))
    for text in (versus("a", "b"), versus("a", "b", noise_specs=["a", "aa"])):
        assert "noise: deterministic, noise not measured" in text and "A/A gap 0.0" not in text
        assert "verdict: GAIN: deterministic, noise not measured" in text


def test_temperature_zero_without_a_pair_uses_interval_and_sign_test(harnesses):
    batch("a", [harnesses["base"]], passing(0))
    batch("b", [harnesses["new"]], passing(*range(10)))
    text = versus("a", "b")
    assert "no A/A pair; both sides ran at temperature 0" in text and "verdict: GAIN" in text
    # Once the candidate has run twice and differed, that pair is measured noise again.
    batch("c", [harnesses["new"]], passing(0, 1), seed=3)
    assert "WITHIN NOISE" in versus("a", "c")


def test_differing_thinking_is_warned(harnesses):
    batch("a", [harnesses["base"]], passing(0))
    batch("b", [harnesses["new"]], FakeClient(lambda r: ChatResponse("yes", reasoning="hmm")))
    assert "observed thinking differs" in versus("a", "b")

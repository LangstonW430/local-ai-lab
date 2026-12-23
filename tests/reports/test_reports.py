import json

import pytest

from fakes import Bench, write_harness
from lab.cli import main
from lab.clients.fake import FakeClient
from lab.core.access import LockedSplitError
from lab.core.config import data_dir
from lab.core.types import ChatResponse, ClientError, Usage
from lab.grading.study import ruling_key
from lab.reports.compare import bootstrap_interval, compare, sign_test
from lab.reports.data import ReportError, load_batch
from lab.reports.report import render
from lab.runner.batch import BatchSpec, run_batch
from lab.storage import Store
from lab.tasks.study.bench import StudyBench

TASKS = 12


def passing(*numbers):
    """A model that answers correctly for these task numbers."""
    return FakeClient(lambda r: "yes" if int(r.messages[-1].content.split()[-1]) in numbers else "no")


@pytest.fixture
def harnesses(tmp_path):
    return {name: write_harness(tmp_path, name) for name in ("base", "new")}


@pytest.fixture
def sampled(harnesses):
    """The same two harnesses at a temperature above 0, where an A/A pair is needed."""
    for folder in harnesses.values():
        with open(f"{folder}/harness.toml", "a", encoding="utf-8") as f:
            f.write("[sampling]\ntemperature = 0.7\n")
    return harnesses


def batch(name, folders, client, bench=None, split="tune", **spec):
    run_batch(BatchSpec(name, "study", split, folders, **spec), bench or Bench(TASKS, split=split), client,
              Store(), out=lambda line: None)


def report(name, **options):
    with Store() as store:
        return render(load_batch(store, name, **options))


def versus(*specs, **options):
    with Store() as store:
        return compare(store, list(specs), **options)


def test_pass_rate_is_averaged_over_tasks_not_runs(harnesses):
    batch("a", [harnesses["base"]], passing(0), bench=Bench(2), repeats=1)
    batch("a", [harnesses["base"]], passing(0, 1), bench=Bench(2), repeats=3, task_ids=["task-0"])
    # task-0 passed 3 of 3, task-1 0 of 1: 50% over tasks, not 75% over runs.
    text = report("a")
    assert "pass rate          50%" in text and "3/3" in text and "0/1" in text
    assert "not yet run" in text  # task-1 repeats 1 and 2


def test_unreported_values_are_unknown_not_zero(harnesses):
    client = FakeClient(lambda r: ChatResponse("yes", usage=Usage()))
    batch("a", [harnesses["base"]], client)
    text = report("a")
    assert "tokens read        unknown" in text and "time to 1st token  unknown" in text


def test_infrastructure_errors_are_excluded_and_warned(harnesses):
    replies = iter(["yes", ClientError("down"), "yes"])
    batch("a", [harnesses["base"]], FakeClient(lambda r: next(replies)), bench=Bench(3))
    text = report("a")
    assert "excluded 1 infrastructure error(s)" in text and "pass rate          100%" in text


def test_no_gain_is_claimed_without_an_aa_pair(sampled):
    batch("a", [sampled["base"]], passing(0))
    batch("b", [sampled["new"]], passing(*range(10)))
    text = versus("a", "b")
    assert "NOISE UNMEASURED" in text and "8% -> 83%" in text and "better 9, worse 0" in text


def test_gain_needs_to_beat_noise_and_uncertainty(harnesses, tmp_path):
    both = [harnesses["base"], harnesses["new"]]

    def client(base, new):
        # Harness `new` sends a marker so the fake model can tell them apart.
        return FakeClient(lambda r: "yes" if int(r.messages[-1].content.split()[-1])
                          in (new if r.messages[-1].content.startswith("NEW") else base) else "no")

    marked = write_harness(tmp_path / "m", "new", (
        "reply = ctx.chat([Message('user', 'NEW ' + ctx.task.content)])\nreturn HarnessResult(reply.content)"
    ))
    both = [harnesses["base"], marked]
    batch("x", both, client({0, 1}, set(range(10))))
    batch("aa", [harnesses["base"]], client({0, 1, 2}, set()))  # A/A: one task flips, 8.3 points
    text = versus("x:base", "x:new")
    assert "A/A gap 8.3 points, 1 of 12 tasks changed" in text
    assert "verdict: GAIN" in text and "95% bootstrap interval" in text

    # The same files ran in several batches: every such pair counts, and the largest gap wins.
    batch("y", both, client({0, 1}, {0, 1, 2}))
    assert "A/A gap 66.7" not in text and "WITHIN NOISE" in versus("y:base", "y:new")
    batch("z", both, client({0, 1}, {0, 1, 2, 3}))
    assert "WITHIN NOISE" in versus("z:base", "z:new")  # `new` itself varied from 25% to 83%
    assert "includes zero" in versus("z:base", "z:new", noise_specs=["x:base", "aa"])


def test_mismatched_setups_are_refused_or_flagged(harnesses):
    batch("a", [harnesses["base"]], passing(0))
    batch("b", [harnesses["new"]], FakeClient(lambda r: "yes", context_length=8192))
    with pytest.raises(ReportError, match="context_length differs"):
        versus("a", "b")
    forced = versus("a", "b", force=True)
    assert "!!! MISMATCH" in forced and "NO CLAIM" in forced

    batch("c", [harnesses["new"]], passing(0), bench=Bench(TASKS, version="2"))
    with pytest.raises(ReportError, match="edited"):
        versus("a", "c")


def test_sampling_differences_are_flagged(harnesses, tmp_path):
    hot = write_harness(tmp_path / "hot", "hot")
    with open(f"{hot}/harness.toml", "a", encoding="utf-8") as f:
        f.write("[sampling]\ntemperature = 0.7\n")
    batch("a", [harnesses["base"]], passing(0))
    batch("b", [hot], passing(0))
    assert "temperature differs" in versus("a", "b")


def test_check_split_shows_pass_rates_only(harnesses):
    both = [harnesses["base"], harnesses["new"]]
    batch("c", both, passing(0, 1, 2), split="check")
    batch("d", [harnesses["base"]], passing(0, 1, 2), split="check")
    for text in (report("c"), versus("c:base", "c:new"), versus("c:base", "d")):
        assert "25%" in text
        for leak in ("task-", "DETAIL", "wrong_answer", "bootstrap", "better", "tokens", "steps",
                     "time per", "changed", "transcript"):
            assert leak not in text, leak


def test_check_split_never_compares_partial_task_sets(harnesses, monkeypatch):
    # The runner refuses check subsets; force them to test the reports' own guard.
    def any_subset(bench, split, task_ids):
        return [t for t in bench.load_tasks(split) if not task_ids or t.id in task_ids]

    monkeypatch.setattr("lab.runner.batch.select_tasks", any_subset)
    batch("c", [harnesses["base"]], passing(0), split="check")
    batch("d", [harnesses["new"]], passing(0), split="check", task_ids=[f"task-{i}" for i in range(11)])
    with pytest.raises(ReportError, match="whole check split"):
        versus("c", "d", force=True)
    batch("one", [harnesses["base"]], passing(0), split="check", task_ids=["task-0"])
    text = report("one")
    assert "fewer than" in text and "%" not in text
    # Each whole in its own day, but the split grew in between.
    batch("e", [harnesses["new"]], passing(0), split="check", bench=Bench(TASKS + 1, split="check"))
    with pytest.raises(ReportError, match="exactly the same"):
        versus("c", "e", force=True)


def test_locked_needs_the_flag_and_is_logged(harnesses):
    batch("l", [harnesses["base"]], passing(0), split="locked", allow_locked=True)
    with pytest.raises(LockedSplitError):
        report("l")
    assert "batch l: study/locked" in report("l", allow_locked=True)
    log = (data_dir().parent / "locked" / "access.log").read_text(encoding="utf-8")
    assert "report\tbatch l" in log


def test_study_rulings_apply_when_reading(tmp_path):
    harness = write_harness(tmp_path, "ask")
    answer = json.dumps({"answer": "a newt and a frog", "document": "quillmarsh-handbook.md", "page": 1})
    run_batch(BatchSpec("s", "study", "tune", [harness], task_ids=["study-sample-01"], skip_preflight=True),
              StudyBench(), FakeClient(lambda r: answer), Store(), out=lambda line: None)
    assert "pass rate          0%" in report("s") and "await your ruling" in report("s")
    details = Store().query_runs(batch="s")[0]["details"]
    path = data_dir() / "study" / "rulings.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({ruling_key(details["question_fp"], details["normalized_answer"]): True}))
    text = report("s")
    assert "pass rate          100%" in text and "await" not in text
    assert Store().query_runs(batch="s")[0]["passed"] is False  # stored rows are not rewritten


def test_cli(harnesses, capsys):
    batch("a", [harnesses["base"]], passing(0))
    assert main(["report"]) == 0 and "a  study/tune" in capsys.readouterr().out
    assert main(["report", "--batch", "a"]) == 0
    assert main(["report", "--batch", "nope"]) == 2
    assert main(["compare", "a"]) == 2
    assert "error:" in capsys.readouterr().err


def test_statistics():
    assert sign_test(0, 0) == 1.0 and sign_test(5, 0) == 2 / 32 and sign_test(3, 3) == 1.0
    assert bootstrap_interval([0.0] * 10) == (0.0, 0.0)
    low, high = bootstrap_interval([1.0] * 5 + [0.0] * 5)
    assert 0.1 <= low < 0.5 < high <= 0.9

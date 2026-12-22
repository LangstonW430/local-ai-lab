"""Run a harness through the real runner against a scripted model."""

import json
import shutil
from pathlib import Path

from lab.clients.fake import FakeClient
from lab.core.config import lab_root, repo_root
from lab.core.types import ChatResponse, ToolCall, Usage
from lab.runner.batch import BatchSpec, run_batch
from lab.storage import Store
from lab.tasks.bugfix.bench import BugfixBench

FIXTURES = Path(__file__).parents[1] / "bugfix" / "fixtures"
FIXED = (FIXTURES / "t01/reference/src/format.ts").read_text(encoding="utf-8")


def bugfix_bench() -> BugfixBench:
    return BugfixBench(FIXTURES)


def call(name: str, /, **arguments) -> ChatResponse:
    raw = json.dumps(arguments)
    return ChatResponse("", tool_calls=(ToolCall(f"id{abs(hash(name + raw))}", name, arguments, raw),),
                        finish_reason="tool_calls", usage=Usage(100, 10), ttft_s=0.01)


def variant(tmp_path: Path, harness: str, **replacements: str) -> str:
    """A copy of harnesses/<harness> with `key = value` lines changed in harness.toml."""
    folder = tmp_path / "variants" / harness
    shutil.copytree(repo_root() / "harnesses" / harness, folder, dirs_exist_ok=True)
    path = folder / "harness.toml"
    lines = path.read_text(encoding="utf-8").split("\n")
    for key, value in replacements.items():
        lines = [f"{key} = {value}" if line.startswith(f"{key} =") else line for line in lines]
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(folder)


def run(harness: str, bench, client: FakeClient, batch: str = "b"):
    """(rows, transcript entries of the last run)."""
    store = Store()
    split = "tune"
    run_batch(BatchSpec(batch, bench.id, split, [harness], skip_preflight=True), bench, client, store,
              out=lambda line: None, hang_grace_s=20)
    rows = store.query_runs(batch=batch)
    transcript = (lab_root() / rows[-1]["transcript_path"]).read_text(encoding="utf-8")
    return rows, [json.loads(line) for line in transcript.splitlines()]


def tool_results(entries):
    return [(e["call"]["name"], e["result"]["ok"], e["result"]["output"]) for e in entries if e["kind"] == "tool"]

"""c05 must only pass for a fix that reads a date as a local day. Anchoring it at a fixed
UTC hour is right in some time zones only, and the hidden tests have to show that."""

from pathlib import Path

import pytest

from lab.core.config import repo_root
from lab.grading.bugfix import grade_workspace
from lab.tasks.bugfix import loader
from lab.tools import fsutil

pytestmark = pytest.mark.slow
C05 = repo_root() / "benchmarks" / "bugfix" / "tasks" / "c05"
BUGGY = (C05 / "project/src/dates.ts").read_text()


# 09:00 and 10:00 passed the London, Los Angeles and Auckland tests; 12:00 is the usual guess.
@pytest.mark.parametrize("anchor", ["T09:00:00Z", "T10:00:00Z", "T12:00:00Z"])
def test_anchoring_at_a_fixed_utc_hour_fails(tmp_path: Path, anchor):
    data = loader.load_task(C05, "check")
    lazy = BUGGY.replace("new Date(value)", "new Date(`${value}" + anchor + "`)")
    assert lazy != BUGGY
    fsutil.write_tree(tmp_path, {**data.project, "src/dates.ts": lazy.encode()})
    result = grade_workspace(data, tmp_path)
    assert not result.passed, result.details

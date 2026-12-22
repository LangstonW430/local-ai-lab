import pytest

from lab.runner import batch


def test_check_split_cannot_be_narrowed_to_single_tasks():
    with pytest.raises(batch.BatchError):
        batch.select_tasks(None, "check", ["c01"])

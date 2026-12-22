import sqlite3

import pytest

from lab.core.access import LockedSplitError
from lab.core.config import db_path, locked_dir
from lab.storage import Store


def start(store, split="tune", task="t1", repeat=0, batch="b"):
    store.save_batch(batch, "study", split, {"seed": 0})
    return store.start_run(
        batch_id=batch, task_id=task, task_hash="h", bench="study", split=split, harness="plain",
        harness_version="1", harness_hash="hh", repeat=repeat, seed=1, client="fake", model_id="m",
        model_file_hash=None, engine=None, engine_version=None, context_length=10,
        settings_json='{"max_steps": 1}', transcript_path=None,
    )


def test_run_lifecycle_and_query():
    with Store() as store:
        run = start(store)
        assert store.done_keys("b") == set()
        redo = start(store)  # a crashed row is replaced, not duplicated
        store.finish_run(redo, "done", passed=True, review_flag=False, thinking=None, details={"k": 1})
        rows = store.query_runs(batch="b", harness="plain", split="tune", bench="study")
        assert len(rows) == 1 and rows[0]["passed"] is True and rows[0]["thinking"] is None
        assert rows[0]["details"] == {"k": 1} and rows[0]["settings"] == {"max_steps": 1}
        assert store.done_keys("b") == {("t1", "plain", "1", 0)}
        with pytest.raises(ValueError):
            start(store)
        assert store.list_batches() == [
            {"id": "b", "created_at": store.get_batch("b")["created_at"], "bench": "study", "split": "tune",
             "done": 1, "running": 0, "infra_error": 0}
        ]
    assert run


def test_locked_rows_need_permission_and_are_logged():
    with Store() as store:
        start(store, split="locked")
        assert store.query_runs() == []
        assert store.query_runs(split="locked") == []
        assert len(store.query_runs(allow_locked=True)) == 1
    assert "read results" in (locked_dir() / "access.log").read_text(encoding="utf-8")
    assert LockedSplitError


def test_uncommitted_work_is_not_left_behind():
    with Store() as store:
        start(store)
        with pytest.raises(sqlite3.Error):
            with store._write() as db:
                db.execute("DELETE FROM runs")
                db.execute("SELECT * FROM missing")
        assert len(store.query_runs()) == 1


def test_newer_schema_is_refused():
    Store().close()
    db = sqlite3.connect(db_path())
    db.execute("PRAGMA user_version=99")
    db.close()
    with pytest.raises(ValueError):
        Store()


def test_model_hash_is_cached_by_size_and_mtime(tmp_path):
    model = tmp_path / "m.gguf"
    model.write_bytes(b"abc")
    hashed = []
    with Store() as store:
        first = store.model_hash(model, hashed.append)
        assert store.model_hash(model, hashed.append) == first and len(hashed) == 1
        model.write_bytes(b"abcd")
        assert store.model_hash(model, hashed.append) != first and len(hashed) == 2
    assert first == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

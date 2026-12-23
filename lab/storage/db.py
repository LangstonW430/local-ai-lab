"""All SQL lives here. See docs/running.md for the read API.

Safe to kill at any moment: WAL journal, synchronous=FULL, and every change is one
transaction.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from lab.core.access import require_access
from lab.core.config import db_path
from lab.core.context import clean_text

SCHEMA_VERSION = 2
OPEN_RETRY_S = 10.0
_SCHEMA = Path(__file__).resolve().parents[1] / "core" / "schema.sql"
_RESULT_COLUMNS = (
    "passed", "score", "error_type", "review_flag", "thinking", "steps", "total_time_s", "ttft_s",
    "tokens_read", "tokens_written", "tokens_reprocessed", "cost_usd", "details_json", "finished_at",
    "server_failures",
)
_START_COLUMNS = (
    "batch_id", "task_id", "task_hash", "bench", "split", "harness", "harness_version", "harness_hash",
    "repeat", "seed", "client", "model_id", "model_file_hash", "engine", "engine_version",
    "context_length", "settings_json", "transcript_path",
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = self._open()

    def _open(self) -> sqlite3.Connection:
        """Open and check the schema. Just after another process is killed, Windows can
        still be releasing its WAL files and SQLite reports an I/O error, so retry."""
        deadline = time.monotonic() + OPEN_RETRY_S
        while True:
            db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            try:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("PRAGMA foreign_keys=ON")
                self._apply_schema(db)
                return db
            except sqlite3.OperationalError:
                db.close()
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
            except BaseException:
                db.close()
                raise

    def _apply_schema(self, db: sqlite3.Connection) -> None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise ValueError(f"{self.path} has schema {version}, newer than this code ({SCHEMA_VERSION})")
        if version == SCHEMA_VERSION:
            return  # opening for reading must not need the write lock
        db.execute("BEGIN IMMEDIATE")
        # Read again under the write lock: another process may have migrated meanwhile.
        version = db.execute("PRAGMA user_version").fetchone()[0]
        for statement in _SCHEMA.read_text(encoding="utf-8").split(";\n"):
            if statement.strip():
                db.execute(statement)
        if version == 1:
            db.execute("ALTER TABLE runs ADD COLUMN server_failures INTEGER NOT NULL DEFAULT 0")
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        db.execute("COMMIT")

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield self._db
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    # -- batches
    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        row = self._db.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if row is None:
            return None
        batch = dict(row)
        batch["config"] = json.loads(batch.pop("config_json"))
        return batch

    def save_batch(self, batch_id: str, bench: str, split: str, config: dict[str, Any]) -> None:
        """Create the batch, or update the config of an existing one."""
        with self._write() as db:
            db.execute(
                "INSERT INTO batches (id, created_at, bench, split, config_json) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET config_json = excluded.config_json",
                (batch_id, now(), bench, split, json.dumps(config, sort_keys=True)),
            )

    # -- runs
    def done_keys(self, batch_id: str) -> set[tuple[str, str, str, int]]:
        rows = self._db.execute(
            "SELECT task_id, harness, harness_version, repeat FROM runs WHERE batch_id = ? AND status = 'done'",
            (batch_id,),
        )
        return {tuple(row) for row in rows}

    def open_runs(self, batch_id: str) -> dict[tuple[str, str, str, int], tuple[str, int]]:
        """(status, server_failures) of every run of the batch that is not done."""
        rows = self._db.execute(
            "SELECT task_id, harness, harness_version, repeat, status, server_failures FROM runs "
            "WHERE batch_id = ? AND status != 'done'",
            (batch_id,),
        )
        return {tuple(row)[:4]: (row["status"], row["server_failures"]) for row in rows}

    def batch_cost(self, batch_id: str) -> float:
        row = self._db.execute("SELECT SUM(cost_usd) FROM runs WHERE batch_id = ?", (batch_id,)).fetchone()
        return row[0] or 0.0

    def start_run(self, **fields: Any) -> int:
        """Write the 'running' row, replacing a crashed or infra_error attempt."""
        if set(fields) != set(_START_COLUMNS):
            raise ValueError(f"start_run needs exactly {_START_COLUMNS}")
        key = (fields["batch_id"], fields["task_id"], fields["harness"], fields["harness_version"], fields["repeat"])
        where = "batch_id = ? AND task_id = ? AND harness = ? AND harness_version = ? AND repeat = ?"
        with self._write() as db:
            old = db.execute(f"SELECT status, server_failures FROM runs WHERE {where}", key).fetchone()
            if old is not None and old["status"] == "done":
                raise ValueError(f"run already finished: {key}")
            db.execute(f"DELETE FROM runs WHERE {where}", key)
            columns = ", ".join(_START_COLUMNS)
            marks = ", ".join("?" * len(_START_COLUMNS))
            cursor = db.execute(
                f"INSERT INTO runs ({columns}, status, started_at, server_failures) "
                f"VALUES ({marks}, 'running', ?, ?)",
                [*(fields[c] for c in _START_COLUMNS), now(), old["server_failures"] if old else 0],
            )
        return cursor.lastrowid

    def finish_run(self, run_id: int, status: str, **results: Any) -> None:
        if status not in ("done", "infra_error"):
            raise ValueError(f"bad final status {status!r}")
        if "details" in results:
            results["details_json"] = json.dumps(results.pop("details"), ensure_ascii=False, default=repr)
        # Grading details can hold text decoded from model output: keep it writable.
        results = {k: clean_text(v) if isinstance(v, str) else v for k, v in results.items()}
        results["finished_at"] = now()
        unknown = set(results) - set(_RESULT_COLUMNS)
        if unknown:
            raise ValueError(f"unknown run columns {sorted(unknown)}")
        for flag in ("passed", "thinking", "review_flag"):
            if isinstance(results.get(flag), bool):
                results[flag] = int(results[flag])
        assignments = "".join(f", {c} = ?" for c in results)
        with self._write() as db:
            db.execute(
                f"UPDATE runs SET status = ?{assignments} WHERE id = ?", [status, *results.values(), run_id]
            )

    # -- read API
    def query_runs(
        self,
        *,
        batch: str | None = None,
        bench: str | None = None,
        split: str | None = None,
        harness: str | None = None,
        status: str | None = None,
        allow_locked: bool = False,
    ) -> list[dict[str, Any]]:
        """Runs as dicts, oldest first. passed/thinking/review_flag are bools (or None),
        `settings` and `details` are parsed.

        Locked rows are returned only with allow_locked=True, which is logged. Callers
        showing check rows may show nothing but the pass rate."""
        if allow_locked:
            require_access("locked", allow_locked=True, action="read results", note=batch or "")
        clauses, values = [], []
        for column, value in (("batch_id", batch), ("bench", bench), ("split", split),
                              ("harness", harness), ("status", status)):
            if value is not None:
                clauses.append(f"{column} = ?")
                values.append(value)
        if not allow_locked:
            clauses.append("split != 'locked'")
        sql = "SELECT * FROM runs"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        rows = []
        for raw in self._db.execute(sql + " ORDER BY id", values):
            row = dict(raw)
            for flag in ("passed", "thinking", "review_flag"):
                row[flag] = None if row[flag] is None else bool(row[flag])
            row["settings"] = json.loads(row.pop("settings_json"))
            row["details"] = json.loads(row.pop("details_json") or "{}")
            rows.append(row)
        return rows

    def list_batches(self, *, bench: str | None = None, split: str | None = None) -> list[dict[str, Any]]:
        """id, created_at, bench, split, and counts of runs by status. No task details."""
        sql = (
            "SELECT b.id, b.created_at, b.bench, b.split, "
            "COALESCE(SUM(r.status = 'done'), 0) AS done, "
            "COALESCE(SUM(r.status = 'running'), 0) AS running, "
            "COALESCE(SUM(r.status = 'infra_error'), 0) AS infra_error "
            "FROM batches b LEFT JOIN runs r ON r.batch_id = b.id "
            "WHERE (:bench IS NULL OR b.bench = :bench) AND (:split IS NULL OR b.split = :split) "
            "GROUP BY b.id ORDER BY b.created_at, b.id"
        )
        return [dict(row) for row in self._db.execute(sql, {"bench": bench, "split": split})]

    # -- model hashes
    def model_hash(self, path: str | Path, on_hash: Callable[[Path], None] | None = None) -> str:
        """SHA-256 of a model file, cached by path, size and modification time."""
        path = Path(path).resolve()
        stat = path.stat()
        row = self._db.execute("SELECT * FROM model_hashes WHERE path = ?", (str(path),)).fetchone()
        if row is not None and row["size"] == stat.st_size and row["mtime"] == stat.st_mtime:
            return row["sha256"]
        if on_hash:
            on_hash(path)
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        with self._write() as db:
            db.execute(
                "INSERT OR REPLACE INTO model_hashes (path, size, mtime, sha256) VALUES (?, ?, ?, ?)",
                (str(path), stat.st_size, stat.st_mtime, digest),
            )
        return digest

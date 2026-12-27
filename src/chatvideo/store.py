"""SQLite metadata store: projects, shots, assets, jobs and the cost ledger.

Asset files live under ``<home>/data``. Small private review recordings are
stored separately in SQLite so they share the marker's transaction and lifetime.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    ratio TEXT NOT NULL DEFAULT '16:9',
    style TEXT NOT NULL DEFAULT '',
    settings TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS shots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    prompt TEXT NOT NULL DEFAULT '',
    narration TEXT NOT NULL DEFAULT '',
    duration REAL NOT NULL DEFAULT 5,
    first_asset TEXT,
    last_asset TEXT,
    clip_asset TEXT,
    link_next INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    project_id TEXT,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    mime TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    duration REAL,
    bytes INTEGER,
    thumb TEXT,
    job_id TEXT,
    inputs TEXT NOT NULL DEFAULT '[]',
    label TEXT NOT NULL DEFAULT '',
    starred INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS review_markers (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    reviewer TEXT NOT NULL,
    time_ms INTEGER NOT NULL CHECK(time_ms >= 0),
    note TEXT NOT NULL DEFAULT '',
    drawing TEXT NOT NULL DEFAULT '[]',
    resolved INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS review_timeline ON review_markers(asset_id, reviewer, time_ms, created_at);
CREATE TABLE IF NOT EXISTS review_recordings (
    marker_id TEXT PRIMARY KEY NOT NULL REFERENCES review_markers(id) ON DELETE CASCADE,
    wav BLOB NOT NULL CHECK(typeof(wav) = 'blob' AND length(wav) > 44)
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    project_id TEXT,
    shot_id TEXT,
    capability TEXT NOT NULL,
    channel TEXT NOT NULL,
    params TEXT NOT NULL DEFAULT '{}',
    inputs TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0,
    upstream_id TEXT,
    outputs TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    cost REAL NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'CNY',
    group_id TEXT,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner, created_at);
CREATE INDEX IF NOT EXISTS assets_owner ON assets(owner, created_at);
CREATE INDEX IF NOT EXISTS shots_project ON shots(project_id, position);
"""

JOB_ACTIVE = ("queued", "submitting", "running", "downloading")
JOB_DONE = ("succeeded", "failed", "cancelled")

_JSON_FIELDS = {"settings", "inputs", "params", "outputs", "drawing"}
MAX_TIMELINE_AUDIO = 128 * 1024 * 1024
# SQLite can read the length of a BLOB without loading its contents.
_MARKER_SELECT = (
    "SELECT id, time_ms, note, drawing, resolved, length(wav) AS recording_bytes "
    "FROM review_markers LEFT JOIN review_recordings ON marker_id = id "
    "WHERE asset_id = ? AND reviewer = ?"
)


def _recording_info(size: int) -> dict[str, int]:
    # Fixed 44-byte WAV header followed by 48,000 signed 16-bit samples/sec.
    return {"duration_ms": max(1, round((size - 44) / 96)), "bytes": size}


class MarkerLimit(ValueError):
    """A review timeline has reached its storage limit."""


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    for key in _JSON_FIELDS & data.keys():
        try:
            data[key] = json.loads(data[key] or "null")
        except ValueError:
            data[key] = None
    if "resolved" in data:
        data["resolved"] = bool(data["resolved"])
    if size := data.pop("recording_bytes", None):
        data["recording"] = _recording_info(size)
    return data


class Store:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def _one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        with self._lock:
            return _row(self._conn.execute(sql, args).fetchone())

    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [_row(item) for item in self._conn.execute(sql, args).fetchall()]  # type: ignore[misc]

    @staticmethod
    def _encode(values: dict[str, Any]) -> dict[str, Any]:
        return {key: (json.dumps(value, ensure_ascii=False) if key in _JSON_FIELDS else value) for key, value in values.items()}

    def _insert(self, table: str, values: dict[str, Any], check: Callable[[], None] | None = None) -> None:
        values = self._encode(values)
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        with self.tx() as conn:
            if check is not None:
                check()
            conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values()))

    def _update(self, table: str, row_id: str, values: dict[str, Any]) -> None:
        if not values:
            return
        values = self._encode(values)
        sets = ", ".join(f"{key} = ?" for key in values)
        with self.tx() as conn:
            conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*values.values(), row_id))

    # projects -------------------------------------------------------------
    def create_project(self, owner: str, name: str, ratio: str = "16:9", style: str = "", settings: dict | None = None) -> dict[str, Any]:
        now = time.time()
        project = {"id": new_id("prj"), "owner": owner, "name": name, "ratio": ratio, "style": style, "settings": settings or {}, "created_at": now, "updated_at": now}
        self._insert("projects", project)
        return self.get_project(project["id"])  # type: ignore[return-value]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM projects WHERE id = ?", (project_id,))

    def list_projects(self, owner: str | None) -> list[dict[str, Any]]:
        if owner is None:
            return self._all("SELECT * FROM projects ORDER BY updated_at DESC")
        return self._all("SELECT * FROM projects WHERE owner = ? ORDER BY updated_at DESC", (owner,))

    def update_project(self, project_id: str, **values: Any) -> dict[str, Any] | None:
        allowed = {key: value for key, value in values.items() if key in {"name", "ratio", "style", "settings"}}
        allowed["updated_at"] = time.time()
        self._update("projects", project_id, allowed)
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> None:
        with self.tx() as conn:
            conn.execute("DELETE FROM shots WHERE project_id = ?", (project_id,))
            conn.execute("UPDATE assets SET project_id = NULL WHERE project_id = ?", (project_id,))
            conn.execute("UPDATE jobs SET project_id = NULL, shot_id = NULL WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    # shots ----------------------------------------------------------------
    def list_shots(self, project_id: str) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM shots WHERE project_id = ? ORDER BY position, created_at", (project_id,))

    def get_shot(self, shot_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM shots WHERE id = ?", (shot_id,))

    def add_shot(self, project_id: str, prompt: str = "", duration: float = 5, narration: str = "", position: int | None = None) -> dict[str, Any]:
        now = time.time()
        if position is None:
            row = self._one("SELECT COALESCE(MAX(position), -1) + 1 AS next FROM shots WHERE project_id = ?", (project_id,))
            position = int(row["next"]) if row else 0
        shot = {"id": new_id("sht"), "project_id": project_id, "position": position, "prompt": prompt, "narration": narration, "duration": duration, "created_at": now, "updated_at": now}
        self._insert("shots", shot)
        self.update_project(project_id)
        return self.get_shot(shot["id"])  # type: ignore[return-value]

    def update_shot(self, shot_id: str, **values: Any) -> dict[str, Any] | None:
        allowed = {key: value for key, value in values.items() if key in {"position", "prompt", "narration", "duration", "first_asset", "last_asset", "clip_asset", "link_next"}}
        allowed["updated_at"] = time.time()
        self._update("shots", shot_id, allowed)
        return self.get_shot(shot_id)

    def delete_shot(self, shot_id: str) -> None:
        with self.tx() as conn:
            conn.execute("DELETE FROM shots WHERE id = ?", (shot_id,))

    def reorder_shots(self, project_id: str, order: list[str]) -> None:
        with self.tx() as conn:
            for index, shot_id in enumerate(order):
                conn.execute("UPDATE shots SET position = ? WHERE id = ? AND project_id = ?", (index, shot_id, project_id))

    # assets ---------------------------------------------------------------
    def add_asset(self, **values: Any) -> dict[str, Any]:
        asset = {"id": values.pop("id", None) or new_id("ast"), "created_at": time.time(), "inputs": [], "label": "", **values}
        self._insert("assets", asset)
        return self.get_asset(asset["id"])  # type: ignore[return-value]

    def get_asset(self, asset_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM assets WHERE id = ?", (asset_id,))

    def list_assets(self, owner: str | None, kind: str | None = None, project_id: str | None = None, starred: bool = False, limit: int = 200) -> list[dict[str, Any]]:
        clauses, args = [], []
        if owner is not None:
            clauses.append("owner = ?")
            args.append(owner)
        if kind:
            clauses.append("kind = ?")
            args.append(kind)
        if project_id:
            clauses.append("project_id = ?")
            args.append(project_id)
        if starred:
            clauses.append("starred = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._all(f"SELECT * FROM assets {where} ORDER BY created_at DESC LIMIT ?", (*args, limit))

    def update_asset(self, asset_id: str, **values: Any) -> dict[str, Any] | None:
        allowed = {key: value for key, value in values.items() if key in {"label", "starred", "project_id", "thumb"}}
        self._update("assets", asset_id, allowed)
        return self.get_asset(asset_id)

    def asset_uses(self, asset_id: str) -> list[dict[str, Any]]:
        """Jobs that consumed this asset (lineage downstream)."""
        return self._all("SELECT j.* FROM jobs j, json_each(j.inputs) e WHERE e.value = ? ORDER BY j.created_at", (asset_id,))

    def delete_asset(self, asset_id: str) -> None:
        with self.tx() as conn:
            conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))

    # Private review timelines. Administrators also annotate under their own user ID.
    def list_markers(self, asset_id: str, reviewer: str) -> list[dict[str, Any]]:
        return self._all(_MARKER_SELECT + " ORDER BY time_ms, created_at, id", (asset_id, reviewer))

    def get_recording(self, asset_id: str, reviewer: str, marker_id: str) -> bytes | None:
        row = self._one(
            "SELECT wav FROM review_recordings JOIN review_markers ON marker_id = id "
            "WHERE asset_id = ? AND reviewer = ? AND id = ?",
            (asset_id, reviewer, marker_id),
        )
        return row["wav"] if row else None

    def save_marker(self, asset_id: str, reviewer: str, changes: dict[str, Any],
                    marker_id: str | None = None) -> dict[str, Any] | None:
        """Create or partially update one marker, keeping edits and limits atomic."""
        lookup = _MARKER_SELECT + " AND id = ?"
        with self.tx() as conn:
            key = (asset_id, reviewer, marker_id or new_id("mrk"))
            if marker_id is None:
                if not conn.execute("SELECT 1 FROM assets WHERE id = ?", (asset_id,)).fetchone():
                    return None
                marker = {"id": key[2], "note": "", "drawing": [], "resolved": False}
            else:
                marker = _row(conn.execute(lookup, key).fetchone())
                if marker is None:
                    return None
            marker.update({field: changes[field] for field in ("time_ms", "note", "drawing", "resolved") if field in changes})
            drawing = json.dumps(marker["drawing"], separators=(",", ":"), allow_nan=False)
            # Bound both the number and total payload returned by the non-paginated list.
            count, used = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(length(CAST(note AS BLOB)) + length(drawing)), 0) "
                "FROM review_markers WHERE asset_id = ? AND reviewer = ? AND id != ?", key,
            ).fetchone()
            if count >= 500 or used + len(marker["note"].encode()) + len(drawing) > 4 * 1024 * 1024:
                raise MarkerLimit("当前视频的个人标记已达 500 条或总计 4 MiB，请先删减标记。")
            values = (marker["time_ms"], marker["note"], drawing, marker["resolved"])
            if marker_id is None:
                conn.execute(
                    "INSERT INTO review_markers (asset_id, reviewer, id, time_ms, note, drawing, resolved, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*key, *values, time.time()),
                )
            else:
                conn.execute(
                    "UPDATE review_markers SET time_ms = ?, note = ?, drawing = ?, resolved = ? "
                    "WHERE asset_id = ? AND reviewer = ? AND id = ?", (*values, *key),
                )
            if "recording" in changes:
                wav = changes["recording"]
                if wav is None:
                    conn.execute("DELETE FROM review_recordings WHERE marker_id = ?", (key[2],))
                    marker.pop("recording", None)
                else:
                    used = conn.execute(
                        "SELECT COALESCE(SUM(length(wav)), 0) FROM review_recordings "
                        "JOIN review_markers ON marker_id = id "
                        "WHERE asset_id = ? AND reviewer = ? AND id != ?", key,
                    ).fetchone()[0]
                    if used + len(wav) > MAX_TIMELINE_AUDIO:
                        raise MarkerLimit("当前视频的个人标记录音总量不能超过 128 MiB，请先移除部分录音。")
                    conn.execute(
                        "INSERT INTO review_recordings (marker_id, wav) VALUES (?, ?) "
                        "ON CONFLICT(marker_id) DO UPDATE SET wav = excluded.wav", (key[2], wav),
                    )
                    marker["recording"] = _recording_info(len(wav))
            return marker

    def delete_marker(self, asset_id: str, reviewer: str, marker_id: str) -> bool:
        with self.tx() as conn:
            return conn.execute(
                "DELETE FROM review_markers WHERE asset_id = ? AND reviewer = ? AND id = ?",
                (asset_id, reviewer, marker_id),
            ).rowcount == 1

    # jobs -----------------------------------------------------------------
    def create_job(self, *, check: Callable[[], None] | None = None, **values: Any) -> dict[str, Any]:
        now = time.time()
        job = {"id": new_id("job"), "status": "queued", "created_at": now, "updated_at": now, "params": {}, "inputs": [], "outputs": [], **values}
        self._insert("jobs", job, check)
        return self.get_job(job["id"])  # type: ignore[return-value]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM jobs WHERE id = ?", (job_id,))

    def update_job(self, job_id: str, **values: Any) -> dict[str, Any] | None:
        values["updated_at"] = time.time()
        self._update("jobs", job_id, values)
        return self.get_job(job_id)

    def transition_job(self, job_id: str, expected: tuple[str, ...], **values: Any) -> bool:
        """Only one process may claim a queued job or begin saving its outputs."""
        values = self._encode({**values, "updated_at": time.time()})
        sets = ", ".join(f"{name} = ?" for name in values)
        marks = ", ".join("?" for _ in expected)
        with self.tx() as conn:
            return conn.execute(
                f"UPDATE jobs SET {sets} WHERE id = ? AND status IN ({marks})",
                (*values.values(), job_id, *expected),
            ).rowcount == 1

    def list_jobs(self, owner: str | None, status: tuple[str, ...] | None = None, project_id: str | None = None, since: float | None = None, limit: int = 100) -> list[dict[str, Any]]:
        clauses, args = [], []
        if owner is not None:
            clauses.append("owner = ?")
            args.append(owner)
        if status:
            clauses.append(f"status IN ({', '.join('?' for _ in status)})")
            args.extend(status)
        if project_id:
            clauses.append("project_id = ?")
            args.append(project_id)
        if since is not None:
            clauses.append("updated_at > ?")
            args.append(since)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._all(f"SELECT * FROM jobs {where} ORDER BY created_at DESC LIMIT ?", (*args, limit))

    def claim_next_job(self, busy_channels: set[str] | None = None) -> dict[str, Any] | None:
        """Move the oldest queued job to 'submitting' atomically."""
        with self.tx() as conn:
            rows = conn.execute("SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at").fetchall()
            for row in rows:
                if busy_channels and row["channel"] in busy_channels:
                    continue
                now = time.time()
                conn.execute("UPDATE jobs SET status = 'submitting', started_at = ?, updated_at = ? WHERE id = ?", (now, now, row["id"]))
                return self.get_job(row["id"])
        return None

    def requeue_interrupted(self) -> int:
        """After a restart: jobs with an upstream id resume polling, others go back to the queue."""
        with self.tx() as conn:
            resumed = conn.execute("UPDATE jobs SET status = 'running' WHERE status IN ('running', 'downloading') AND upstream_id IS NOT NULL").rowcount
            # A provider may already have accepted a paid submission when the
            # process died before persisting its upstream id. Never replay it.
            conn.execute("UPDATE jobs SET status = 'failed', finished_at = ?, updated_at = ?, error = ? "
                         "WHERE status IN ('submitting','running','downloading') AND upstream_id IS NULL AND cost > 0",
                         (time.time(), time.time(), "[restart] 提交结果未知，请核对服务商记录后再决定是否重试"))
            conn.execute("UPDATE jobs SET status = 'queued' WHERE status IN ('submitting', 'running', 'downloading') AND upstream_id IS NULL")
        return resumed

    # ledger ---------------------------------------------------------------
    def committed(self, owner: str | None, since: float) -> float:
        """Include outstanding reservations when checking the available budget."""
        where = "((status='succeeded' AND finished_at >= ?) OR status IN ('queued','submitting','running','downloading'))"
        values: tuple = (since,)
        if owner is not None:
            where += " AND owner = ?"
            values += (owner,)
        row = self._one(f"SELECT COALESCE(SUM(cost),0) AS total FROM jobs WHERE {where}", values)
        return float(row["total"])

    def spent(self, owner: str | None = None, since: float | None = None) -> float:
        clauses, args = ["status = 'succeeded'"], []
        if owner is not None:
            clauses.append("owner = ?")
            args.append(owner)
        if since is not None:
            clauses.append("finished_at >= ?")
            args.append(since)
        row = self._one(f"SELECT COALESCE(SUM(cost), 0) AS total FROM jobs WHERE {' AND '.join(clauses)}", tuple(args))
        return float(row["total"]) if row else 0.0

    def spending_by(self, since: float | None = None) -> list[dict[str, Any]]:
        args: tuple = ()
        where = "WHERE status = 'succeeded'"
        if since is not None:
            where += " AND finished_at >= ?"
            args = (since,)
        return self._all(f"SELECT owner, channel, COUNT(*) AS jobs, SUM(cost) AS cost FROM jobs {where} GROUP BY owner, channel ORDER BY cost DESC", args)

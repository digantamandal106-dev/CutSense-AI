"""SQLite persistence layer for CutSense AI projects, VAD results, and analyses."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from app.utils.paths import DB_PATH

_CREATE_PROJECTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source_filename TEXT NOT NULL,
    source_path TEXT NOT NULL,
    audio_path TEXT NOT NULL,
    status TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""

_CREATE_VAD_RESULTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS vad_results (
    project_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    segments_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
)
"""

_CREATE_ANALYSIS_RESULTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS analysis_results (
    project_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    model_size TEXT NOT NULL,
    language_requested TEXT NOT NULL,
    detected_language TEXT,
    language_probability REAL,
    device_used TEXT NOT NULL,
    compute_type_used TEXT NOT NULL,
    fallback_used INTEGER NOT NULL,
    fallback_reason TEXT,
    summary_json TEXT NOT NULL,
    segments_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
)
"""

_CREATE_TIMELINE_STATES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS timeline_states (
    project_id TEXT PRIMARY KEY,
    fps REAL NOT NULL,
    total_duration REAL NOT NULL,
    has_manual_edits INTEGER NOT NULL,
    summary_json TEXT NOT NULL,
    segments_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
)
"""


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    """Create SQLite tables safely without altering existing project/VAD/analysis rows."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(_CREATE_PROJECTS_TABLE_SQL)
            conn.execute(_CREATE_VAD_RESULTS_TABLE_SQL)
            conn.execute(_CREATE_ANALYSIS_RESULTS_TABLE_SQL)
            conn.execute(_CREATE_TIMELINE_STATES_TABLE_SQL)


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    metadata = json.loads(row["metadata_json"])
    return {
        "id": row["id"],
        "name": row["name"],
        "source_filename": row["source_filename"],
        "source_path": row["source_path"],
        "audio_path": row["audio_path"],
        "status": row["status"],
        "metadata": metadata,
        "created_at": row["created_at"],
    }


def insert_project(record: dict[str, Any], db_path: Path = DB_PATH) -> None:
    """Insert a newly processed project row into SQLite."""
    init_db(db_path)
    metadata_json = json.dumps(record["metadata"], ensure_ascii=False)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO projects (
                    id, name, source_filename, source_path, audio_path,
                    status, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["id"],
                    record["name"],
                    record["source_filename"],
                    record["source_path"],
                    record["audio_path"],
                    record["status"],
                    metadata_json,
                    record["created_at"],
                ),
            )


def update_project_status(
    project_id: str,
    status: str,
    db_path: Path = DB_PATH,
) -> None:
    """Update a project's lifecycle status."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(
                "UPDATE projects SET status = ? WHERE id = ?",
                (status, project_id),
            )


def list_projects(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Return all projects ordered newest first."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT id, name, source_filename, source_path, audio_path,
                   status, metadata_json, created_at
            FROM projects
            ORDER BY created_at DESC, rowid DESC
            """
        ).fetchall()
    return [_row_to_dict(row) for row in rows]


def get_project(project_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Return a single project record by ID, or None if missing."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        row = conn.execute(
            """
            SELECT id, name, source_filename, source_path, audio_path,
                   status, metadata_json, created_at
            FROM projects
            WHERE id = ?
            """,
            (project_id,),
        ).fetchone()
    return _row_to_dict(row) if row is not None else None


def delete_project(project_id: str, db_path: Path = DB_PATH) -> bool:
    """Delete a project row (cascading to child tables) and return True if deleted."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        with conn:
            cursor = conn.execute(
                "DELETE FROM projects WHERE id = ?",
                (project_id,),
            )
            return cursor.rowcount > 0


def upsert_vad_result(
    *,
    project_id: str,
    status: str,
    summary: dict[str, Any],
    segments: list[dict[str, Any]],
    updated_at: str,
    db_path: Path = DB_PATH,
) -> None:
    """Store or replace VAD output for a project and update its status atomically."""
    init_db(db_path)
    summary_json = json.dumps(summary, ensure_ascii=False)
    segments_json = json.dumps(segments, ensure_ascii=False)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO vad_results (
                    project_id, status, summary_json, segments_json, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    status = excluded.status,
                    summary_json = excluded.summary_json,
                    segments_json = excluded.segments_json,
                    updated_at = excluded.updated_at
                """,
                (project_id, status, summary_json, segments_json, updated_at),
            )
            conn.execute(
                "UPDATE projects SET status = ? WHERE id = ?",
                (status, project_id),
            )


def get_vad_result(project_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Return saved VAD summary and segments for a project, or None if unavailable."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        row = conn.execute(
            """
            SELECT project_id, status, summary_json, segments_json
            FROM vad_results
            WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "project_id": row["project_id"],
        "status": row["status"],
        "summary": json.loads(row["summary_json"]),
        "segments": json.loads(row["segments_json"]),
    }


def upsert_analysis_result(
    *,
    payload: dict[str, Any],
    updated_at: str,
    db_path: Path = DB_PATH,
) -> None:
    """Store or replace Phase 4 analysis output and update project status atomically."""
    init_db(db_path)
    summary_json = json.dumps(payload["summary"], ensure_ascii=False)
    segments_json = json.dumps(payload["segments"], ensure_ascii=False)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO analysis_results (
                    project_id, status, model_size, language_requested,
                    detected_language, language_probability, device_used,
                    compute_type_used, fallback_used, fallback_reason,
                    summary_json, segments_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    status = excluded.status,
                    model_size = excluded.model_size,
                    language_requested = excluded.language_requested,
                    detected_language = excluded.detected_language,
                    language_probability = excluded.language_probability,
                    device_used = excluded.device_used,
                    compute_type_used = excluded.compute_type_used,
                    fallback_used = excluded.fallback_used,
                    fallback_reason = excluded.fallback_reason,
                    summary_json = excluded.summary_json,
                    segments_json = excluded.segments_json,
                    updated_at = excluded.updated_at
                """,
                (
                    payload["project_id"],
                    payload["status"],
                    payload["model_size"],
                    payload["language_requested"],
                    payload.get("detected_language"),
                    payload.get("language_probability"),
                    payload["device_used"],
                    payload["compute_type_used"],
                    1 if payload.get("fallback_used") else 0,
                    payload.get("fallback_reason"),
                    summary_json,
                    segments_json,
                    updated_at,
                ),
            )
            conn.execute(
                "UPDATE projects SET status = ? WHERE id = ?",
                (payload["status"], payload["project_id"]),
            )


def get_analysis_result(project_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Return saved Phase 4 analysis output for a project, or None if unavailable."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        row = conn.execute(
            """
            SELECT project_id, status, model_size, language_requested,
                   detected_language, language_probability, device_used,
                   compute_type_used, fallback_used, fallback_reason,
                   summary_json, segments_json
            FROM analysis_results
            WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "project_id": row["project_id"],
        "status": row["status"],
        "model_size": row["model_size"],
        "language_requested": row["language_requested"],
        "detected_language": row["detected_language"],
        "language_probability": row["language_probability"],
        "device_used": row["device_used"],
        "compute_type_used": row["compute_type_used"],
        "fallback_used": bool(row["fallback_used"]),
        "fallback_reason": row["fallback_reason"],
        "summary": json.loads(row["summary_json"]),
        "segments": json.loads(row["segments_json"]),
    }


def upsert_timeline_state(
    *,
    payload: dict[str, Any],
    updated_at: str,
    db_path: Path = DB_PATH,
) -> None:
    """Store or replace manual timeline decisions without altering AI tables."""
    init_db(db_path)
    summary_json = json.dumps(payload["summary"], ensure_ascii=False)
    segments_json = json.dumps(payload["segments"], ensure_ascii=False)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO timeline_states (
                    project_id, fps, total_duration, has_manual_edits,
                    summary_json, segments_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    fps = excluded.fps,
                    total_duration = excluded.total_duration,
                    has_manual_edits = excluded.has_manual_edits,
                    summary_json = excluded.summary_json,
                    segments_json = excluded.segments_json,
                    updated_at = excluded.updated_at
                """,
                (
                    payload["project_id"],
                    float(payload["fps"]),
                    float(payload["total_duration"]),
                    1 if payload.get("has_manual_edits") else 0,
                    summary_json,
                    segments_json,
                    updated_at,
                ),
            )


def get_timeline_state(project_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Return saved timeline state for a project, or None if not saved yet."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        row = conn.execute(
            """
            SELECT project_id, fps, total_duration, has_manual_edits,
                   summary_json, segments_json, updated_at
            FROM timeline_states
            WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "project_id": row["project_id"],
        "fps": float(row["fps"]),
        "total_duration": float(row["total_duration"]),
        "has_manual_edits": bool(row["has_manual_edits"]),
        "updated_at": row["updated_at"],
        "summary": json.loads(row["summary_json"]),
        "segments": json.loads(row["segments_json"]),
    }


def delete_timeline_state(project_id: str, db_path: Path = DB_PATH) -> None:
    """Delete saved manual timeline overrides for a project (keeps AI tables intact)."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(
                "DELETE FROM timeline_states WHERE project_id = ?",
                (project_id,),
            )

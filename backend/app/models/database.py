"""SQLite persistence layer for CutSense AI projects."""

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


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    """Create the SQLite database file and projects table if needed."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(_CREATE_PROJECTS_TABLE_SQL)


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

"""Account- and guest-session-scoped snapshots for Plan workflows."""

from __future__ import annotations

import json
import math
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.services.founder_context import MEMORY_DB, connect_founder_database


WORKFLOW_ACTIONS = {
    "idea": frozenset({"assessment"}),
    "numbers": frozenset({"assessment"}),
    "businessPlan": frozenset({"generate"}),
    "funding": frozenset({"assessment"}),
    "pitch": frozenset({"concisePitch"}),
}
MAX_INPUT_BYTES = 64 * 1024
MAX_STATE_BYTES = 128 * 1024


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    connection = connect_founder_database(db_path or MEMORY_DB)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS plan_history (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            workflow TEXT NOT NULL,
            action TEXT NOT NULL,
            inputs_json TEXT NOT NULL,
            state_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_plan_history_owner_created
        ON plan_history(session_id, created_at DESC, id DESC)
        """
    )
    return connection


def _json_object(value: Any, label: str, max_bytes: int) -> str:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object.")
    try:
        serialized = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(f"{label} must contain valid JSON values.") from error
    if len(serialized.encode("utf-8")) > max_bytes:
        raise ValueError(f"{label} is too large.")
    return serialized


def _validate_input_values(inputs: dict[str, Any]) -> None:
    for key, value in inputs.items():
        if not isinstance(key, str) or not key or len(key) > 100:
            raise ValueError("Inputs contain an invalid field name.")
        if isinstance(value, str):
            if len(value) > 10_000:
                raise ValueError("An input field is too long.")
        elif isinstance(value, bool) or value is None:
            continue
        elif isinstance(value, int):
            continue
        elif isinstance(value, float) and math.isfinite(value):
            continue
        else:
            raise ValueError("Input fields must be simple values.")


def _item_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "workflow": row["workflow"],
        "action": row["action"],
        "inputs": json.loads(row["inputs_json"]),
        "state": json.loads(row["state_json"]),
        "created_at": row["created_at"],
    }


def _validate_record(
    workflow: str,
    action: str,
    inputs: Any,
    state: Any,
) -> tuple[str, str]:
    if workflow not in WORKFLOW_ACTIONS:
        raise ValueError("Unsupported Plan workflow.")
    if action not in WORKFLOW_ACTIONS[workflow]:
        raise ValueError("Unsupported action for this Plan workflow.")
    if not isinstance(inputs, dict):
        raise ValueError("Inputs must be an object.")
    _validate_input_values(inputs)
    return (
        _json_object(inputs, "Inputs", MAX_INPUT_BYTES),
        _json_object(state, "Plan state", MAX_STATE_BYTES),
    )


def save_plan(
    session_id: str,
    workflow: str,
    action: str,
    inputs: Any,
    state: Any,
    db_path: Path | None = None,
) -> dict[str, Any]:
    inputs_json, state_json = _validate_record(workflow, action, inputs, state)
    record_id = uuid.uuid4().hex
    created_at = datetime.now(timezone.utc).isoformat()
    connection = _connect(db_path)
    try:
        connection.execute(
            """
            INSERT INTO plan_history (
                id, session_id, workflow, action, inputs_json, state_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                session_id,
                workflow,
                action,
                inputs_json,
                state_json,
                created_at,
            ),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT id, workflow, action, inputs_json, state_json, created_at
            FROM plan_history
            WHERE id = ? AND session_id = ?
            """,
            (record_id, session_id),
        ).fetchone()
        return _item_from_row(row)
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_plan(
    session_id: str,
    record_id: str,
    inputs: Any,
    state: Any,
    db_path: Path | None = None,
) -> dict[str, Any] | None:
    if not isinstance(inputs, dict):
        raise ValueError("Inputs must be an object.")
    _validate_input_values(inputs)
    inputs_json = _json_object(inputs, "Inputs", MAX_INPUT_BYTES)
    state_json = _json_object(state, "Plan state", MAX_STATE_BYTES)
    connection = _connect(db_path)
    try:
        cursor = connection.execute(
            """
            UPDATE plan_history
            SET inputs_json = ?, state_json = ?
            WHERE id = ? AND session_id = ?
            """,
            (inputs_json, state_json, record_id, session_id),
        )
        if cursor.rowcount != 1:
            return None
        connection.commit()
        row = connection.execute(
            """
            SELECT id, workflow, action, inputs_json, state_json, created_at
            FROM plan_history
            WHERE id = ? AND session_id = ?
            """,
            (record_id, session_id),
        ).fetchone()
        return _item_from_row(row)
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_plans(
    session_id: str,
    limit: int = 50,
    offset: int = 0,
    db_path: Path | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Invalid Plan history limit.")
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            """
            SELECT id, workflow, action, inputs_json, state_json, created_at
            FROM plan_history
            WHERE session_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (session_id, limit + 1, offset),
        ).fetchall()
        has_more = len(rows) > limit
        return [_item_from_row(row) for row in rows[:limit]], has_more
    finally:
        connection.close()


def delete_plan(
    session_id: str,
    record_id: str,
    db_path: Path | None = None,
) -> bool:
    connection = _connect(db_path)
    try:
        cursor = connection.execute(
            "DELETE FROM plan_history WHERE id = ? AND session_id = ?",
            (record_id, session_id),
        )
        connection.commit()
        return cursor.rowcount == 1
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()

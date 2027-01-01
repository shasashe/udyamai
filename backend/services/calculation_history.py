"""Account-scoped storage for deterministic financial calculation snapshots."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.services.founder_context import MEMORY_DB, connect_founder_database


CALCULATOR_TYPES = frozenset({
    "startupBudget",
    "productCosting",
    "sellingPrice",
    "profitLoss",
    "unitEconomics",
    "breakEven",
    "cashFlow",
    "scenarios",
})
MAX_SNAPSHOT_BYTES = 64 * 1024


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    connection = connect_founder_database(db_path or MEMORY_DB)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS financial_calculation_history (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            calculator_type TEXT NOT NULL,
            inputs_json TEXT NOT NULL,
            results_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_financial_history_account_type
        ON financial_calculation_history(session_id, calculator_type, created_at DESC)
        """
    )
    return connection


def _snapshot_json(value: Any, label: str) -> str:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object.")
    try:
        serialized = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(f"{label} must contain valid JSON values.") from error
    if len(serialized.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise ValueError(f"{label} is too large.")
    return serialized


def _item_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "calculator_type": row["calculator_type"],
        "inputs": json.loads(row["inputs_json"]),
        "results": json.loads(row["results_json"]),
        "created_at": row["created_at"],
    }


def save_calculation(
    session_id: str,
    calculator_type: str,
    inputs: Any,
    results: Any,
    db_path: Path | None = None,
) -> dict[str, Any]:
    if calculator_type not in CALCULATOR_TYPES:
        raise ValueError("Unsupported calculator type.")
    inputs_json = _snapshot_json(inputs, "Inputs")
    results_json = _snapshot_json(results, "Results")
    if results.get("valid") is not True and results.get("ok") is not True:
        raise ValueError("Only a completed calculation can be saved.")

    record_id = uuid.uuid4().hex
    created_at = datetime.now(timezone.utc).isoformat()
    connection = _connect(db_path)
    try:
        connection.execute(
            """
            INSERT INTO financial_calculation_history (
                id, session_id, calculator_type, inputs_json, results_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (record_id, session_id, calculator_type, inputs_json, results_json, created_at),
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT id, calculator_type, inputs_json, results_json, created_at
            FROM financial_calculation_history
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


def list_calculations(
    session_id: str,
    calculator_type: str | None,
    limit: int,
    offset: int,
    db_path: Path | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    if calculator_type is not None and calculator_type not in CALCULATOR_TYPES:
        raise ValueError("Unsupported calculator type.")
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Invalid history page.")

    connection = _connect(db_path)
    try:
        query = """
            SELECT id, calculator_type, inputs_json, results_json, created_at
            FROM financial_calculation_history
            WHERE session_id = ?
        """
        parameters: list[Any] = [session_id]
        if calculator_type is not None:
            query += " AND calculator_type = ?"
            parameters.append(calculator_type)
        query += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
        parameters.extend((limit + 1, offset))
        rows = connection.execute(query, parameters).fetchall()
        has_more = len(rows) > limit
        return [_item_from_row(row) for row in rows[:limit]], has_more
    finally:
        connection.close()


def delete_calculation(
    session_id: str,
    record_id: str,
    db_path: Path | None = None,
) -> bool:
    connection = _connect(db_path)
    try:
        cursor = connection.execute(
            "DELETE FROM financial_calculation_history WHERE id = ? AND session_id = ?",
            (record_id, session_id),
        )
        connection.commit()
        return cursor.rowcount == 1
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()

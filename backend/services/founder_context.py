"""Guest-session-isolated founder facts and extractive conversation memory."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


ROOT = Path(__file__).resolve().parents[2]
MEMORY_DB = ROOT / "data" / "founder_context.sqlite3"
GUEST_ANSWER_LIMIT = 20
PROFILE_BUSINESS_ID = "__profile__"
PROFILE_FIELDS = {
    "name": "Founder name",
    "preferred_language": "Preferred language",
    "location": "Location",
    "city": "City",
    "state": "State",
    "business_idea": "Business idea",
    "industry": "Industry or activity",
    "business_stage": "Business stage",
    "budget": "Available budget",
    "skills": "Skills and experience",
    "equipment": "Equipment and infrastructure",
    "target_customers": "Target customers",
    "goal": "Business goal",
}
BUDGET_RE = re.compile(
    r"(?:my\s+budget|available\s+budget|available\s+funds?|budget|बजट)\s*"
    r"(?:is|of|:|=|है)?\s*₹?\s*([0-9][0-9,]*(?:\.\d+)?)",
    re.IGNORECASE,
)
HYPOTHETICAL_RE = re.compile(
    r"\b(?:if|what if|suppose|imagine|hypothetical|for example|example|assume|"
    r"might|could|would)\b|अगर|मान लीजिए|कल्पना|उदाहरण",
    re.IGNORECASE,
)


def _connect(db_path: Path | str = MEMORY_DB) -> sqlite3.Connection:
    if isinstance(db_path, str):
        # A URI from temporary_memory(): this database exists only in RAM.
        connection = sqlite3.connect(db_path, timeout=15, uri=True)
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(db_path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS founder_facts (
            session_id TEXT NOT NULL,
            business_id TEXT NOT NULL,
            fact_key TEXT NOT NULL,
            value_json TEXT NOT NULL,
            source TEXT NOT NULL,
            status TEXT NOT NULL,
            confidence REAL NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(session_id, business_id, fact_key)
        );
        CREATE TABLE IF NOT EXISTS conversation_messages (
            session_id TEXT NOT NULL,
            business_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            message_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(session_id, business_id, message_hash, role)
        );
        CREATE INDEX IF NOT EXISTS idx_conversation_recent
            ON conversation_messages(session_id, business_id, created_at);
        CREATE TABLE IF NOT EXISTS conversation_summaries (
            session_id TEXT NOT NULL,
            business_id TEXT NOT NULL,
            summary TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(session_id, business_id)
        );
        CREATE TABLE IF NOT EXISTS guest_answer_usage (
            session_id TEXT PRIMARY KEY,
            answer_count INTEGER NOT NULL DEFAULT 0 CHECK(answer_count >= 0),
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS guest_answer_reservations (
            session_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(session_id, request_id)
        );
        CREATE TABLE IF NOT EXISTS active_businesses (
            session_id TEXT PRIMARY KEY,
            business_id TEXT NOT NULL,
            industry TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS claimed_guest_sessions (
            guest_session_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            claimed_at TEXT NOT NULL,
            guest_business_id TEXT,
            guest_industry TEXT,
            guest_business_updated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS invalidated_guest_sessions (
            guest_session_id TEXT PRIMARY KEY,
            invalidated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS founder_fact_conflicts (
            account_session_id TEXT NOT NULL,
            guest_session_id TEXT NOT NULL,
            business_id TEXT NOT NULL,
            fact_key TEXT NOT NULL,
            value_json TEXT NOT NULL,
            source TEXT NOT NULL,
            status TEXT NOT NULL,
            confidence REAL NOT NULL,
            updated_at TEXT NOT NULL,
            resolved_at TEXT,
            PRIMARY KEY(
                account_session_id, guest_session_id, business_id, fact_key
            )
        );
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_conversations_owner_updated
            ON conversations(session_id, updated_at DESC);
        """
    )
    _add_conversation_column(connection)
    return connection


def _add_conversation_column(connection: sqlite3.Connection) -> None:
    """Older databases have messages without a conversation; the column is only added."""
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(conversation_messages)")}
    if "conversation_id" not in columns:
        try:
            connection.execute("ALTER TABLE conversation_messages ADD COLUMN conversation_id TEXT")
        except sqlite3.OperationalError as error:
            # Another request may have added it at the same moment.
            if "duplicate column" not in str(error):
                raise
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_messages_conversation "
        "ON conversation_messages(conversation_id, created_at)"
    )


@contextmanager
def temporary_memory() -> Iterator[str]:
    """A private founder database in RAM, gone when the block ends.

    Guest chats use it so they get the same context handling as accounts while
    nothing a guest says or enters is ever written to disk.
    """
    uri = f"file:guest-{uuid.uuid4().hex}?mode=memory&cache=shared"
    keep_alive = _connect(uri)
    try:
        yield uri
    finally:
        keep_alive.close()


def connect_founder_database(db_path: Path = MEMORY_DB) -> sqlite3.Connection:
    return _connect(db_path)


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def session_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def account_session_id(user_id: str) -> str:
    return f"account:{user_id}"


class GuestSessionClaimed(PermissionError):
    """Raised when a guest session has already been claimed by another account."""


def is_guest_session_claimed(
    session_id: str,
    db_path: Path = MEMORY_DB,
) -> bool:
    connection = _connect(db_path)
    try:
        return connection.execute(
            "SELECT 1 FROM claimed_guest_sessions WHERE guest_session_id = ?",
            (session_id,),
        ).fetchone() is not None
    finally:
        connection.close()


def is_guest_session_unavailable(
    session_id: str,
    db_path: Path = MEMORY_DB,
) -> bool:
    connection = _connect(db_path)
    try:
        return connection.execute(
            """
            SELECT 1 FROM claimed_guest_sessions WHERE guest_session_id = ?
            UNION ALL
            SELECT 1 FROM invalidated_guest_sessions WHERE guest_session_id = ?
            LIMIT 1
            """,
            (session_id, session_id),
        ).fetchone() is not None
    finally:
        connection.close()


def invalidate_guest_session(
    session_id: str,
    db_path: Path = MEMORY_DB,
) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", session_id or ""):
        raise ValueError("Invalid guest session.")

    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT OR IGNORE INTO invalidated_guest_sessions (
                guest_session_id, invalidated_at
            ) VALUES (?, ?)
            """,
            (session_id, _now()),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _canonical_session_id(
    connection: sqlite3.Connection,
    session_id: str,
) -> str:
    if session_id.startswith("account:"):
        return session_id
    row = connection.execute(
        "SELECT user_id FROM claimed_guest_sessions WHERE guest_session_id = ?",
        (session_id,),
    ).fetchone()
    return account_session_id(row["user_id"]) if row else session_id


def claim_guest_session_in_transaction(
    connection: sqlite3.Connection,
    guest_session_id: str,
    user_id: str,
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{64}", guest_session_id or ""):
        raise ValueError("Invalid guest session.")

    target_session_id = account_session_id(user_id)
    claimed = connection.execute(
        "SELECT user_id FROM claimed_guest_sessions WHERE guest_session_id = ?",
        (guest_session_id,),
    ).fetchone()
    if claimed:
        if claimed["user_id"] != user_id:
            raise GuestSessionClaimed("Guest session has already been claimed.")
        used_row = connection.execute(
            "SELECT answer_count FROM guest_answer_usage WHERE session_id = ?",
            (target_session_id,),
        ).fetchone()
        return {
            "already_claimed": True,
            "guest_answers_used": int(used_row["answer_count"]) if used_row else 0,
        }
    invalidated = connection.execute(
        "SELECT 1 FROM invalidated_guest_sessions WHERE guest_session_id = ?",
        (guest_session_id,),
    ).fetchone()
    if invalidated:
        raise GuestSessionClaimed("Guest session is no longer available.")

    active = connection.execute(
        """
        SELECT business_id, industry, updated_at FROM active_businesses
        WHERE session_id = ?
        """,
        (guest_session_id,),
    ).fetchone()
    connection.execute(
        """
        INSERT INTO claimed_guest_sessions (
            guest_session_id, user_id, claimed_at, guest_business_id,
            guest_industry, guest_business_updated_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            guest_session_id,
            user_id,
            _now(),
            active["business_id"] if active else None,
            active["industry"] if active else None,
            active["updated_at"] if active else None,
        ),
    )

    guest_facts = connection.execute(
        """
        SELECT business_id, fact_key, value_json, source, status, confidence, updated_at
        FROM founder_facts WHERE session_id = ?
        """,
        (guest_session_id,),
    ).fetchall()
    for fact in guest_facts:
        current = connection.execute(
            """
            SELECT value_json FROM founder_facts
            WHERE session_id = ? AND business_id = ? AND fact_key = ?
            """,
            (target_session_id, fact["business_id"], fact["fact_key"]),
        ).fetchone()
        if current is None:
            connection.execute(
                """
                INSERT INTO founder_facts (
                    session_id, business_id, fact_key, value_json, source,
                    status, confidence, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    target_session_id,
                    fact["business_id"],
                    fact["fact_key"],
                    fact["value_json"],
                    fact["source"],
                    fact["status"],
                    fact["confidence"],
                    fact["updated_at"],
                ),
            )
        elif current["value_json"] != fact["value_json"]:
            connection.execute(
                """
                INSERT OR IGNORE INTO founder_fact_conflicts (
                    account_session_id, guest_session_id, business_id, fact_key,
                    value_json, source, status, confidence, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    target_session_id,
                    guest_session_id,
                    fact["business_id"],
                    fact["fact_key"],
                    fact["value_json"],
                    fact["source"],
                    fact["status"],
                    fact["confidence"],
                    fact["updated_at"],
                ),
            )
    connection.execute(
        "DELETE FROM founder_facts WHERE session_id = ?",
        (guest_session_id,),
    )

    connection.execute(
        """
        INSERT OR IGNORE INTO conversation_messages (
            session_id, business_id, role, content, message_hash, created_at, conversation_id
        )
        SELECT ?, business_id, role, content, message_hash, created_at, conversation_id
        FROM conversation_messages
        WHERE session_id = ?
        ORDER BY created_at, rowid
        """,
        (target_session_id, guest_session_id),
    )
    connection.execute(
        "DELETE FROM conversation_messages WHERE session_id = ?",
        (guest_session_id,),
    )
    connection.execute(
        "UPDATE conversations SET session_id = ? WHERE session_id = ?",
        (target_session_id, guest_session_id),
    )

    guest_summaries = connection.execute(
        """
        SELECT business_id, summary, updated_at
        FROM conversation_summaries WHERE session_id = ?
        """,
        (guest_session_id,),
    ).fetchall()
    for summary in guest_summaries:
        current = connection.execute(
            """
            SELECT summary, updated_at FROM conversation_summaries
            WHERE session_id = ? AND business_id = ?
            """,
            (target_session_id, summary["business_id"]),
        ).fetchone()
        if current is None:
            connection.execute(
                """
                UPDATE conversation_summaries SET session_id = ?
                WHERE session_id = ? AND business_id = ?
                """,
                (target_session_id, guest_session_id, summary["business_id"]),
            )
            continue
        summaries = list(dict.fromkeys((current["summary"], summary["summary"])))
        connection.execute(
            """
            UPDATE conversation_summaries SET summary = ?, updated_at = ?
            WHERE session_id = ? AND business_id = ?
            """,
            (
                "\n\n".join(s for s in summaries if s),
                max(current["updated_at"], summary["updated_at"]),
                target_session_id,
                summary["business_id"],
            ),
        )
        connection.execute(
            """
            DELETE FROM conversation_summaries
            WHERE session_id = ? AND business_id = ?
            """,
            (guest_session_id, summary["business_id"]),
        )

    account_active = connection.execute(
        "SELECT 1 FROM active_businesses WHERE session_id = ?",
        (target_session_id,),
    ).fetchone()
    if active:
        if account_active:
            connection.execute(
                "DELETE FROM active_businesses WHERE session_id = ?",
                (guest_session_id,),
            )
        else:
            connection.execute(
                "UPDATE active_businesses SET session_id = ? WHERE session_id = ?",
                (target_session_id, guest_session_id),
            )

    guest_usage = connection.execute(
        """
        SELECT answer_count, updated_at FROM guest_answer_usage
        WHERE session_id = ?
        """,
        (guest_session_id,),
    ).fetchone()
    account_usage = connection.execute(
        """
        SELECT answer_count, updated_at FROM guest_answer_usage
        WHERE session_id = ?
        """,
        (target_session_id,),
    ).fetchone()
    if guest_usage:
        if account_usage:
            connection.execute(
                """
                UPDATE guest_answer_usage SET answer_count = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (
                    int(account_usage["answer_count"]) + int(guest_usage["answer_count"]),
                    max(account_usage["updated_at"], guest_usage["updated_at"]),
                    target_session_id,
                ),
            )
            connection.execute(
                "DELETE FROM guest_answer_usage WHERE session_id = ?",
                (guest_session_id,),
            )
        else:
            connection.execute(
                "UPDATE guest_answer_usage SET session_id = ? WHERE session_id = ?",
                (target_session_id, guest_session_id),
            )

    connection.execute(
        """
        INSERT OR IGNORE INTO guest_answer_reservations (
            session_id, request_id, created_at
        )
        SELECT ?, request_id, created_at FROM guest_answer_reservations
        WHERE session_id = ?
        """,
        (target_session_id, guest_session_id),
    )
    connection.execute(
        "DELETE FROM guest_answer_reservations WHERE session_id = ?",
        (guest_session_id,),
    )

    used_row = connection.execute(
        "SELECT answer_count FROM guest_answer_usage WHERE session_id = ?",
        (target_session_id,),
    ).fetchone()
    return {
        "already_claimed": False,
        "guest_answers_used": int(used_row["answer_count"]) if used_row else 0,
    }


def claim_guest_session(
    guest_session_id: str,
    user_id: str,
    db_path: Path = MEMORY_DB,
) -> dict[str, Any]:
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        result = claim_guest_session_in_transaction(
            connection,
            guest_session_id,
            user_id,
        )
        connection.commit()
        return result
    except (sqlite3.Error, PermissionError, RuntimeError, ValueError):
        connection.rollback()
        raise
    finally:
        connection.close()


def get_active_business_id(session_id: str, db_path: Path = MEMORY_DB) -> str | None:
    connection = _connect(db_path)
    try:
        session_id = _canonical_session_id(connection, session_id)
        row = connection.execute(
            "SELECT business_id FROM active_businesses WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return row["business_id"] if row else None
    finally:
        connection.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_message(content: str) -> str:
    match = re.search(r"Founder says:\s*(.*)$", content, re.IGNORECASE | re.DOTALL)
    cleaned = match.group(1).strip() if match else content.strip()
    return cleaned[:12000]


def _fact_value(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()[:1000]
    return value


def save_profile(
    session_id: str,
    profile: dict[str, Any],
    business_id: str = "default",
    db_path: Path = MEMORY_DB,
    update_active_business: bool = True,
) -> None:
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        session_id = _canonical_session_id(connection, session_id)
        now = _now()
        profile_items = {
            "name": profile.get("name"),
            "preferred_language": profile.get("preferred_language"),
            "location": profile.get("location"),
            "city": profile.get("city"),
            "state": profile.get("state"),
            "business_idea": profile.get("business_idea"),
            "industry": profile.get("industry"),
            "business_stage": profile.get("business_stage"),
            "budget": profile.get("budget"),
            "skills": profile.get("skills"),
            "equipment": profile.get("equipment"),
            "target_customers": profile.get("target_customers"),
            "goal": profile.get("goal"),
        }
        for key, raw_value in profile_items.items():
            value = _fact_value(raw_value)
            if value is None or value == "":
                continue
            target_business_id = (
                PROFILE_BUSINESS_ID if key in {"name", "preferred_language"} else business_id
            )
            connection.execute(
                """
                INSERT INTO founder_facts (
                    session_id, business_id, fact_key, value_json, source,
                    status, confidence, updated_at
                ) VALUES (?, ?, ?, ?, 'founder_profile_input', 'confirmed', 1.0, ?)
                ON CONFLICT(session_id, business_id, fact_key) DO UPDATE SET
                    value_json=excluded.value_json, source=excluded.source,
                    status=excluded.status, confidence=excluded.confidence,
                    updated_at=excluded.updated_at
                """,
                (
                    session_id,
                    target_business_id,
                    key,
                    json.dumps(value, ensure_ascii=False),
                    now,
                ),
            )
            connection.execute(
                """
                UPDATE founder_fact_conflicts SET resolved_at = ?
                WHERE account_session_id = ? AND business_id = ?
                  AND fact_key = ? AND resolved_at IS NULL
                """,
                (now, session_id, target_business_id, key),
            )
        if update_active_business:
            connection.execute(
                """
                INSERT INTO active_businesses(session_id, business_id, industry, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    business_id=excluded.business_id, industry=excluded.industry,
                    updated_at=excluded.updated_at
                """,
                (session_id, business_id, str(profile.get("industry") or ""), now),
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _save_confirmed_fact(
    connection: sqlite3.Connection,
    session_id: str,
    business_id: str,
    key: str,
    value: Any,
) -> None:
    now = _now()
    connection.execute(
        """
        INSERT INTO founder_facts (
            session_id, business_id, fact_key, value_json, source,
            status, confidence, updated_at
        ) VALUES (?, ?, ?, ?, 'explicit_conversation', 'confirmed', 1.0, ?)
        ON CONFLICT(session_id, business_id, fact_key) DO UPDATE SET
            value_json=excluded.value_json, source=excluded.source,
            status=excluded.status, confidence=excluded.confidence,
            updated_at=excluded.updated_at
        """,
        (session_id, business_id, key, json.dumps(value, ensure_ascii=False), now),
    )
    connection.execute(
        """
        UPDATE founder_fact_conflicts SET resolved_at = ?
        WHERE account_session_id = ? AND business_id = ?
          AND fact_key = ? AND resolved_at IS NULL
        """,
        (now, session_id, business_id, key),
    )


def _save_explicit_facts(
    connection: sqlite3.Connection,
    session_id: str,
    business_id: str,
    question: str,
) -> None:
    if HYPOTHETICAL_RE.search(question):
        return

    budget = BUDGET_RE.search(question)
    if budget:
        _save_confirmed_fact(
            connection,
            session_id,
            business_id,
            "budget",
            float(budget.group(1).replace(",", "")),
        )

    captured_facts = (
        (
            "skills",
            re.compile(
                r"\b(?:I know how to|I have experience in|I am skilled in|I am skilled at)\s+"
                r"([^.!?\n]{2,100})|\bI can\s+"
                r"((?:sew|stitch|tailor|bake|cook|weave|embroider|design|repair|"
                r"manage|code|craft|paint)[^.!?\n]{0,80})",
                re.IGNORECASE,
            ),
        ),
        (
            "products",
            re.compile(
                r"\b(?:I make|I sell|my product is|my products are)\s+([^.!?\n]{2,120})",
                re.IGNORECASE,
            ),
        ),
        (
            "target_customers",
            re.compile(
                r"\b(?:my customers are|I sell to|my target customers are)\s+([^.!?\n]{2,120})",
                re.IGNORECASE,
            ),
        ),
        (
            "suppliers",
            re.compile(
                r"\b(?:my supplier is|my suppliers are|I buy from)\s+([^.!?\n]{2,120})",
                re.IGNORECASE,
            ),
        ),
        (
            "challenges",
            re.compile(
                r"\b(?:my challenge is|I struggle with|my main problem is)\s+([^.!?\n]{2,160})",
                re.IGNORECASE,
            ),
        ),
        (
            "decisions",
            re.compile(
                r"\b(?:I decided to|my decision is to)\s+([^.!?\n]{2,160})",
                re.IGNORECASE,
            ),
        ),
        (
            "completed_actions",
            re.compile(
                r"\b(?:I completed|I have completed|I already did)\s+([^.!?\n]{2,160})",
                re.IGNORECASE,
            ),
        ),
    )
    for key, pattern in captured_facts:
        match = pattern.search(question)
        if match:
            value = next((group for group in match.groups() if group), "")
            _save_confirmed_fact(
                connection,
                session_id,
                business_id,
                key,
                value.strip(),
            )

    equipment = re.search(
        r"\bI\s+(?:do not|don't)(?: currently)?\s+have\s+([^.!?\n]{2,100})",
        question,
        re.IGNORECASE,
    )
    if equipment:
        _save_confirmed_fact(
            connection,
            session_id,
            business_id,
            "equipment",
            {"item": equipment.group(1).strip(), "available": False},
        )
    else:
        equipment = re.search(
            r"\bI\s+have\s+(?:(?:a|an|the)\s+)?([^.!?\n]{2,100})",
            question,
            re.IGNORECASE,
        )
        if equipment and re.search(
            r"\b(machine|equipment|oven|mixer|computer|shop|workspace|workshop|vehicle)\b",
            equipment.group(1),
            re.IGNORECASE,
        ):
            _save_confirmed_fact(
                connection,
                session_id,
                business_id,
                "equipment",
                {"item": equipment.group(1).strip(), "available": True},
            )
    hindi_equipment = re.search(
        r"मेरे पास\s+([^.!?\n]{2,100})\s+(नहीं है|है)",
        question,
    )
    if hindi_equipment:
        _save_confirmed_fact(
            connection,
            session_id,
            business_id,
            "equipment",
            {
                "item": hindi_equipment.group(1).strip(),
                "available": hindi_equipment.group(2) == "है",
            },
        )
    hindi_skill = re.search(
        r"मुझे\s+([^.!?\n]{2,100})\s+करना आता है",
        question,
    )
    if hindi_skill:
        _save_confirmed_fact(
            connection,
            session_id,
            business_id,
            "skills",
            hindi_skill.group(1).strip(),
        )

    cost_components = (
        "raw_material", "packaging", "labour", "labor", "transport",
        "utilities", "rent", "other_overhead",
    )
    costs = {}
    for component in cost_components:
        label = component.replace("_", r"[\s_-]+")
        match = re.search(
            rf"\b{label}(?:\s+cost)?\s*(?:is|of|:|=)\s*₹?\s*"
            r"([0-9][0-9,]*(?:\.\d+)?)",
            question,
            re.IGNORECASE,
        )
        if match:
            costs[component] = float(match.group(1).replace(",", ""))
    if costs:
        _save_confirmed_fact(connection, session_id, business_id, "costs", costs)

    price = re.search(
        r"\b(?:selling price|price per unit)\s*(?:is|of|:|=)?\s*₹?\s*"
        r"([0-9][0-9,]*(?:\.\d+)?)",
        question,
        re.IGNORECASE,
    )
    if price:
        _save_confirmed_fact(
            connection,
            session_id,
            business_id,
            "prices",
            {"selling_price": float(price.group(1).replace(",", ""))},
        )


def _extract_summary(newest_first: list[str]) -> str:
    return " | ".join(reversed(list(dict.fromkeys(newest_first))))[-1800:]


def _update_extract_summary(
    connection: sqlite3.Connection,
    session_id: str,
    business_id: str,
) -> None:
    rows = connection.execute(
        """
        SELECT content FROM conversation_messages
        WHERE session_id = ? AND business_id = ? AND role = 'user'
        ORDER BY created_at DESC, rowid DESC LIMIT 12
        """,
        (session_id, business_id),
    ).fetchall()
    summary = _extract_summary([row["content"] for row in rows])
    connection.execute(
        """
        INSERT INTO conversation_summaries(session_id, business_id, summary, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(session_id, business_id) DO UPDATE SET
            summary=excluded.summary, updated_at=excluded.updated_at
        """,
        (session_id, business_id, summary, _now()),
    )


_TITLE_OPENING_RE = re.compile(
    r"^(?:(?:hi|hello|hey|namaste|namaskar|नमस्ते|नमस्कार)(?![\w\u0900-\u097f])[\s,.!।-]*|please\s+|(?:can|could) you\s+(?:please\s+)?|कृपया\s+)+",
    re.IGNORECASE,
)
_TITLE_REQUEST_RE = re.compile(
    r"^.{0,60}?\b(?:I (?:want|need|would like) to|I'd like to|help me(?: to)?)\s+(?=\S+\s+\S)", re.IGNORECASE | re.DOTALL
)


def conversation_title(question: str) -> str:
    """A short title from the founder's own first message."""
    text = " ".join(re.sub(r"[*#`_]+", "", question).split())
    text = _TITLE_OPENING_RE.sub("", text) or text
    text = _TITLE_REQUEST_RE.sub("", text, count=1)
    first = re.split(r"(?<=[.?!।])\s", text, maxsplit=1)[0]
    text = (first if len(first) >= 12 else text).rstrip(" .,:;।")
    if len(text) > 48:
        text = text[:48].rsplit(" ", 1)[0].rstrip(" .,:;-") + "…"
    return (text[:1].upper() + text[1:]) or "New chat"


def conversation_is_available(
    session_id: str, conversation_id: str, db_path: Path = MEMORY_DB
) -> bool:
    """True when the ID is unused or belongs to this founder."""
    connection = _connect(db_path)
    try:
        session_id = _canonical_session_id(connection, session_id)
        row = connection.execute(
            "SELECT session_id FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()
        return row is None or row["session_id"] == session_id
    finally:
        connection.close()


def _group_older_messages(connection: sqlite3.Connection, session_id: str) -> None:
    """Messages saved before conversations existed become one conversation per day."""
    rows = connection.execute(
        """
        SELECT rowid, role, content, created_at FROM conversation_messages
        WHERE session_id = ? AND conversation_id IS NULL
        ORDER BY created_at, rowid
        """,
        (session_id,),
    ).fetchall()
    days: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        day = datetime.fromisoformat(row["created_at"]).astimezone().date().isoformat()
        days.setdefault(day, []).append(row)
    for day_rows in days.values():
        conversation_id = str(uuid.uuid4())
        first = next((row for row in day_rows if row["role"] == "user"), day_rows[0])
        connection.execute(
            "INSERT INTO conversations(id, session_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (
                conversation_id, session_id, conversation_title(first["content"]),
                day_rows[0]["created_at"], day_rows[-1]["created_at"],
            ),
        )
        connection.executemany(
            "UPDATE conversation_messages SET conversation_id = ? WHERE rowid = ?",
            [(conversation_id, row["rowid"]) for row in day_rows],
        )


def list_conversations(
    session_id: str, limit: int = 50, offset: int = 0, db_path: Path = MEMORY_DB
) -> tuple[list[dict[str, Any]], bool]:
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        session_id = _canonical_session_id(connection, session_id)
        _group_older_messages(connection, session_id)
        rows = connection.execute(
            """
            SELECT id, title, created_at, updated_at FROM conversations
            WHERE session_id = ? ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?
            """,
            (session_id, limit + 1, offset),
        ).fetchall()
        connection.commit()
        return [dict(row) for row in rows[:limit]], len(rows) > limit
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_conversation(
    session_id: str, conversation_id: str, db_path: Path = MEMORY_DB
) -> dict[str, Any] | None:
    connection = _connect(db_path)
    try:
        session_id = _canonical_session_id(connection, session_id)
        row = connection.execute(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ? AND session_id = ?",
            (conversation_id, session_id),
        ).fetchone()
        if row is None:
            return None
        messages = connection.execute(
            """
            SELECT role, content, created_at FROM conversation_messages
            WHERE conversation_id = ? AND session_id = ? ORDER BY created_at, rowid
            """,
            (conversation_id, session_id),
        ).fetchall()
        return {**dict(row), "messages": [dict(message) for message in messages]}
    finally:
        connection.close()


def delete_conversation(
    session_id: str, conversation_id: str, db_path: Path = MEMORY_DB
) -> bool:
    """Delete one conversation and its messages, only for its owner."""
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        session_id = _canonical_session_id(connection, session_id)
        deleted = connection.execute(
            "DELETE FROM conversations WHERE id = ? AND session_id = ?",
            (conversation_id, session_id),
        ).rowcount
        if deleted:
            businesses = connection.execute(
                "SELECT DISTINCT business_id FROM conversation_messages WHERE conversation_id = ? AND session_id = ?",
                (conversation_id, session_id),
            ).fetchall()
            connection.execute(
                "DELETE FROM conversation_messages WHERE conversation_id = ? AND session_id = ?",
                (conversation_id, session_id),
            )
            # The stored summary quotes messages, so deleted ones must leave it too.
            for business in businesses:
                _update_extract_summary(connection, session_id, business["business_id"])
        connection.commit()
        return bool(deleted)
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _save_conversation_turn(
    connection: sqlite3.Connection,
    session_id: str,
    business_id: str,
    conversation_id: str,
    turn: list[tuple[str, str]],
    now: str,
) -> None:
    title = conversation_title(next((text for role, text in turn if role == "user"), ""))
    saved = connection.execute(
        """
        INSERT INTO conversations(id, session_id, title, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at
        WHERE conversations.session_id = excluded.session_id
        """,
        (conversation_id, session_id, title, now, now),
    ).rowcount
    if not saved:
        raise PermissionError("Conversation belongs to another session.")
    for role, content in turn:
        # Unique per message, so a repeated question is kept in every place it was asked.
        digest = hashlib.sha256(f"{conversation_id}\n{uuid.uuid4()}".encode("utf-8")).hexdigest()
        connection.execute(
            """
            INSERT INTO conversation_messages (
                session_id, business_id, role, content, message_hash, created_at, conversation_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (session_id, business_id, role, content, digest, now, conversation_id),
        )


def save_conversation(
    session_id: str,
    business_id: str,
    messages: list[dict[str, str]],
    current_question: str,
    db_path: Path = MEMORY_DB,
    conversation_id: str | None = None,
) -> None:
    """Persist only clean, user/assistant turns and update confirmed explicit values.

    With a conversation ID, ``messages`` is just the new turn and is stored in that conversation.
    """
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        session_id = _canonical_session_id(connection, session_id)
        now = _now()
        normalized: list[tuple[str, str]] = []
        for item in messages[-12:]:
            role = item.get("role")
            content = item.get("content")
            if role not in {"user", "assistant"} or not isinstance(content, str):
                continue
            clean = _clean_message(content)
            if clean:
                normalized.append((role, clean))
        if current_question.strip():
            question = current_question.strip()[:12000]
            latest_user_index = next(
                (index for index in range(len(normalized) - 1, -1, -1)
                 if normalized[index][0] == "user"),
                None,
            )
            if latest_user_index is not None:
                normalized[latest_user_index] = ("user", question)
            else:
                normalized.append(("user", question))

        if conversation_id:
            _save_conversation_turn(
                connection, session_id, business_id, conversation_id, normalized, now
            )
            normalized = []
        for role, content in normalized:
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            connection.execute(
                """
                INSERT OR IGNORE INTO conversation_messages (
                    session_id, business_id, role, content, message_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, business_id, role, content, digest, now),
            )
        if current_question.strip():
            _save_explicit_facts(connection, session_id, business_id, current_question)
        _update_extract_summary(connection, session_id, business_id)
        connection.commit()
    except (sqlite3.Error, PermissionError):
        connection.rollback()
        raise
    finally:
        connection.close()


def get_guest_answer_count(session_id: str, db_path: Path = MEMORY_DB) -> int:
    connection = _connect(db_path)
    try:
        session_id = _canonical_session_id(connection, session_id)
        row = connection.execute(
            "SELECT answer_count FROM guest_answer_usage WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return int(row["answer_count"]) if row else 0
    finally:
        connection.close()


def consume_guest_answer(session_id: str, db_path: Path = MEMORY_DB) -> int:
    """Atomically consume one successful answer; raises when the guest cap is reached."""
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        session_id = _canonical_session_id(connection, session_id)
        stale_before = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
        connection.execute(
            "DELETE FROM guest_answer_reservations WHERE created_at < ?",
            (stale_before,),
        )
        row = connection.execute(
            "SELECT answer_count FROM guest_answer_usage WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        count = int(row["answer_count"]) if row else 0
        pending = connection.execute(
            "SELECT COUNT(*) AS count FROM guest_answer_reservations WHERE session_id = ?",
            (session_id,),
        ).fetchone()["count"]
        if count + int(pending) >= GUEST_ANSWER_LIMIT:
            raise PermissionError("Guest AI answer limit reached.")
        next_count = count + 1
        connection.execute(
            """
            INSERT INTO guest_answer_usage(session_id, answer_count, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                answer_count=excluded.answer_count, updated_at=excluded.updated_at
            """,
            (session_id, next_count, _now()),
        )
        connection.commit()
        return next_count
    except (sqlite3.Error, PermissionError):
        connection.rollback()
        raise
    finally:
        connection.close()


def reserve_guest_answer(
    session_id: str,
    request_id: str,
    db_path: Path = MEMORY_DB,
) -> int:
    """Reserve a slot before generation so concurrent requests cannot exceed the cap."""
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        session_id = _canonical_session_id(connection, session_id)
        stale_before = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
        connection.execute(
            "DELETE FROM guest_answer_reservations WHERE created_at < ?",
            (stale_before,),
        )
        row = connection.execute(
            "SELECT answer_count FROM guest_answer_usage WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        completed = int(row["answer_count"]) if row else 0
        pending = connection.execute(
            "SELECT COUNT(*) AS count FROM guest_answer_reservations WHERE session_id = ?",
            (session_id,),
        ).fetchone()["count"]
        if completed + int(pending) >= GUEST_ANSWER_LIMIT:
            raise PermissionError("Guest AI answer limit reached.")
        connection.execute(
            """
            INSERT INTO guest_answer_reservations(session_id, request_id, created_at)
            VALUES (?, ?, ?)
            """,
            (session_id, request_id, _now()),
        )
        connection.commit()
        return completed
    except (sqlite3.Error, PermissionError):
        connection.rollback()
        raise
    finally:
        connection.close()


def complete_guest_answer(
    session_id: str,
    request_id: str,
    db_path: Path = MEMORY_DB,
) -> int:
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        session_id = _canonical_session_id(connection, session_id)
        reservation = connection.execute(
            """
            SELECT 1 FROM guest_answer_reservations
            WHERE session_id = ? AND request_id = ?
            """,
            (session_id, request_id),
        ).fetchone()
        if not reservation:
            raise ValueError("Guest answer reservation was not found.")
        connection.execute(
            "DELETE FROM guest_answer_reservations WHERE session_id = ? AND request_id = ?",
            (session_id, request_id),
        )
        current = connection.execute(
            "SELECT answer_count FROM guest_answer_usage WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        count = (int(current["answer_count"]) if current else 0) + 1
        connection.execute(
            """
            INSERT INTO guest_answer_usage(session_id, answer_count, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                answer_count=excluded.answer_count, updated_at=excluded.updated_at
            """,
            (session_id, count, _now()),
        )
        connection.commit()
        return count
    except (sqlite3.Error, ValueError):
        connection.rollback()
        raise
    finally:
        connection.close()


def release_guest_answer(
    session_id: str,
    request_id: str,
    db_path: Path = MEMORY_DB,
) -> None:
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        session_id = _canonical_session_id(connection, session_id)
        connection.execute(
            "DELETE FROM guest_answer_reservations WHERE session_id = ? AND request_id = ?",
            (session_id, request_id),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def load_founder_context(
    session_id: str,
    business_id: str = "default",
    recent_limit: int = 8,
    db_path: Path = MEMORY_DB,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Founder facts plus recent messages; with a conversation ID, only that conversation's."""
    connection = _connect(db_path)
    try:
        session_id = _canonical_session_id(connection, session_id)
        facts = connection.execute(
            """
            SELECT business_id, fact_key, value_json, source, status, confidence, updated_at
            FROM founder_facts
            WHERE session_id = ? AND business_id IN (?, ?)
            ORDER BY business_id, fact_key
            """,
            (session_id, PROFILE_BUSINESS_ID, business_id),
        ).fetchall()
        messages = connection.execute(
            """
            SELECT role, content, created_at FROM conversation_messages
            WHERE session_id = ? AND business_id = ?
            ORDER BY created_at DESC, rowid DESC LIMIT ?
            """,
            (session_id, business_id, max(1, min(recent_limit, 20))),
        ).fetchall()
        summary = connection.execute(
            """
            SELECT summary, updated_at FROM conversation_summaries
            WHERE session_id = ? AND business_id = ?
            """,
            (session_id, business_id),
        ).fetchone()
        if conversation_id:
            messages = connection.execute(
                """
                SELECT role, content, created_at FROM conversation_messages
                WHERE session_id = ? AND conversation_id = ?
                ORDER BY created_at DESC, rowid DESC LIMIT ?
                """,
                (session_id, conversation_id, max(1, min(recent_limit, 20))),
            ).fetchall()
            asked = connection.execute(
                """
                SELECT content, created_at FROM conversation_messages
                WHERE session_id = ? AND conversation_id = ? AND role = 'user'
                ORDER BY created_at DESC, rowid DESC LIMIT 12
                """,
                (session_id, conversation_id),
            ).fetchall()
            summary = {
                "summary": _extract_summary([row["content"] for row in asked]),
                "updated_at": asked[0]["created_at"],
            } if asked else None
        fact_conflicts = connection.execute(
            """
            SELECT business_id, fact_key, value_json, source, status,
                   confidence, updated_at
            FROM founder_fact_conflicts
            WHERE account_session_id = ?
              AND business_id IN (?, ?)
              AND resolved_at IS NULL
            ORDER BY updated_at DESC
            """,
            (session_id, PROFILE_BUSINESS_ID, business_id),
        ).fetchall()

        confirmed_facts = {}
        unavailable_facts = []
        for row in facts:
            try:
                value = json.loads(row["value_json"])
            except (ValueError, TypeError):
                value = None
                reason = "malformed_json"
            else:
                reason = (
                    "missing_value"
                    if value is None or value == ""
                    else None
                )
            if reason:
                unavailable_facts.append({
                    "business_id": row["business_id"],
                    "fact_key": row["fact_key"],
                    "reason": reason,
                    "source": row["source"],
                    "updated_at": row["updated_at"],
                })
                continue
            confirmed_facts[row["fact_key"]] = {
                "value": value,
                "source": row["source"],
                "status": row["status"],
                "confidence": row["confidence"],
                "updated_at": row["updated_at"],
            }
        conflicts = []
        for row in fact_conflicts:
            conflict = {
                "business_id": row["business_id"],
                "fact_key": row["fact_key"],
                "source": row["source"],
                "status": row["status"],
                "confidence": row["confidence"],
                "updated_at": row["updated_at"],
            }
            try:
                guest_value = json.loads(row["value_json"])
            except (ValueError, TypeError):
                guest_value = None
                reason = "malformed_json"
            else:
                reason = (
                    "missing_value"
                    if guest_value is None or guest_value == ""
                    else None
                )
            if reason:
                conflict["guest_value_unavailable"] = True
                conflict["unavailable_reason"] = reason
                unavailable_facts.append({
                    "business_id": row["business_id"],
                    "fact_key": row["fact_key"],
                    "reason": reason,
                    "source": row["source"],
                    "updated_at": row["updated_at"],
                    "is_conflict": True,
                })
            else:
                conflict["guest_value"] = guest_value
            conflicts.append(conflict)

        return {
            "business_id": business_id,
            "facts": confirmed_facts,
            "fact_conflicts": conflicts,
            "unavailable_facts": unavailable_facts,
            "recent_conversation": [
                dict(row) for row in reversed(messages)
            ],
            "extractive_summary": (
                {"text": summary["summary"], "updated_at": summary["updated_at"]}
                if summary else None
            ),
        }
    finally:
        connection.close()

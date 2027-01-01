from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from backend.services.founder_context import (
    MEMORY_DB,
    claim_guest_session_in_transaction,
    connect_founder_database,
)


SESSION_TTL_SECONDS = 30 * 24 * 60 * 60
LOGIN_WINDOW_SECONDS = 15 * 60
MAX_LOGIN_FAILURES = 10
_LOCAL_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+$")
_DOMAIN_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_SESSION_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_PASSWORD_HASHER = PasswordHasher()


class LoginRateLimited(Exception):
    """Raised when a client has exceeded the failed-login limit."""


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or MEMORY_DB
    connection = connect_founder_database(path)
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS auth_sessions (
            session_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            revoked_at INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_auth_sessions_user
            ON auth_sessions(user_id, expires_at);
        CREATE TABLE IF NOT EXISTS auth_login_attempts (
            attempt_id TEXT PRIMARY KEY,
            client_key TEXT NOT NULL,
            attempted_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_auth_login_attempts_window
            ON auth_login_attempts(client_key, attempted_at);
        """
    )
    return connection


def normalize_email(email: str) -> str:
    value = email.strip()
    if len(value) > 254 or value.count("@") != 1:
        raise ValueError("Enter a valid email address.")

    local, domain = value.rsplit("@", 1)
    if (
        not local
        or len(local) > 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or not _LOCAL_EMAIL_RE.fullmatch(local)
    ):
        raise ValueError("Enter a valid email address.")

    try:
        ascii_domain = domain.encode("idna").decode("ascii")
    except UnicodeError as error:
        raise ValueError("Enter a valid email address.") from error

    labels = ascii_domain.split(".")
    if (
        len(ascii_domain) > 253
        or len(labels) < 2
        or any(not _DOMAIN_LABEL_RE.fullmatch(label) for label in labels)
    ):
        raise ValueError("Enter a valid email address.")

    normalized = f"{local.casefold()}@{ascii_domain.casefold()}"
    if len(normalized) > 254:
        raise ValueError("Enter a valid email address.")
    return normalized


def validate_password(password: str) -> None:
    if not 12 <= len(password) <= 128 or password.isspace():
        raise ValueError("Password must be 12 to 128 characters and cannot be blank.")


def _session_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_session_token() -> str:
    return secrets.token_urlsafe(32)


def _public_user(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "created_at": row["created_at"],
    }


def _create_session(
    connection: sqlite3.Connection,
    user_id: str,
    token: str,
    now: int,
) -> None:
    connection.execute(
        """
        INSERT INTO auth_sessions(session_hash, user_id, created_at, expires_at)
        VALUES (?, ?, ?, ?)
        """,
        (_session_hash(token), user_id, now, now + SESSION_TTL_SECONDS),
    )


def register_account(
    email: str,
    password: str,
    db_path: Path | None = None,
    guest_session_id: str | None = None,
) -> tuple[dict[str, Any], str, dict[str, Any] | None] | None:
    normalized_email = normalize_email(email)
    validate_password(password)
    password_hash = _PASSWORD_HASHER.hash(password)
    token = _new_session_token()
    now = int(time.time())
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        user_id = uuid.uuid4().hex
        try:
            connection.execute(
                """
                INSERT INTO users(id, email, password_hash, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, normalized_email, password_hash, now),
            )
        except sqlite3.IntegrityError:
            connection.rollback()
            return None
        _create_session(connection, user_id, token, now)
        migration = (
            claim_guest_session_in_transaction(connection, guest_session_id, user_id)
            if guest_session_id else None
        )
        row = connection.execute(
            "SELECT id, email, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        connection.commit()
        return _public_user(row), token, migration
    except sqlite3.Error:
        connection.rollback()
        raise
    except (PermissionError, RuntimeError, ValueError):
        connection.rollback()
        raise
    finally:
        connection.close()


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    return _PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


def _verify_password(password_hash: str, password: str) -> bool:
    try:
        return _PASSWORD_HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _check_login_limit(connection: sqlite3.Connection, client_key: str, now: int) -> None:
    count = connection.execute(
        """
        SELECT COUNT(*) AS count FROM auth_login_attempts
        WHERE client_key = ? AND attempted_at > ?
        """,
        (client_key, now - LOGIN_WINDOW_SECONDS),
    ).fetchone()["count"]
    if count >= MAX_LOGIN_FAILURES:
        raise LoginRateLimited


def _reserve_login_attempt(
    connection: sqlite3.Connection,
    client_key: str,
    now: int,
) -> None:
    try:
        connection.execute("BEGIN IMMEDIATE")
        _check_login_limit(connection, client_key, now)
        connection.execute(
            """
            INSERT INTO auth_login_attempts(attempt_id, client_key, attempted_at)
            VALUES (?, ?, ?)
            """,
            (uuid.uuid4().hex, client_key, now),
        )
        connection.execute(
            "DELETE FROM auth_login_attempts WHERE attempted_at <= ?",
            (now - 24 * 60 * 60,),
        )
        connection.commit()
    except LoginRateLimited:
        connection.rollback()
        raise
    except sqlite3.Error:
        connection.rollback()
        raise


def login_account(
    email: str,
    password: str,
    client_key: str,
    db_path: Path | None = None,
    guest_session_id: str | None = None,
) -> tuple[dict[str, Any], str, dict[str, Any] | None] | None:
    connection = _connect(db_path)
    now = int(time.time())
    try:
        _reserve_login_attempt(connection, client_key, now)
        try:
            normalized_email = normalize_email(email)
        except ValueError:
            normalized_email = None

        row = None
        if normalized_email is not None:
            row = connection.execute(
                """
                SELECT id, email, password_hash, created_at
                FROM users WHERE email = ?
                """,
                (normalized_email,),
            ).fetchone()

        password_hash = row["password_hash"] if row else _dummy_password_hash()
        if not _verify_password(password_hash, password) or row is None:
            return None

        token = _new_session_token()
        connection.execute("BEGIN IMMEDIATE")
        _create_session(connection, row["id"], token, now)
        migration = (
            claim_guest_session_in_transaction(connection, guest_session_id, row["id"])
            if guest_session_id else None
        )
        connection.execute(
            "DELETE FROM auth_login_attempts WHERE client_key = ?",
            (client_key,),
        )
        connection.commit()
        return _public_user(row), token, migration
    except LoginRateLimited:
        connection.rollback()
        raise
    except sqlite3.Error:
        connection.rollback()
        raise
    except (PermissionError, RuntimeError, ValueError):
        connection.rollback()
        raise
    finally:
        connection.close()


def change_password(
    user_id: str,
    current_password: str,
    new_password: str,
    current_session_token: str,
    db_path: Path | None = None,
) -> bool:
    validate_password(new_password)
    if new_password == current_password:
        raise ValueError("New password must be different from the current password.")
    if not _SESSION_TOKEN_RE.fullmatch(current_session_token or ""):
        return False

    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT password_hash FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if row is None or not _verify_password(row["password_hash"], current_password):
            connection.rollback()
            return False

        password_hash = _PASSWORD_HASHER.hash(new_password)
        now = int(time.time())
        connection.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (password_hash, user_id),
        )
        connection.execute(
            """
            UPDATE auth_sessions SET revoked_at = ?
            WHERE user_id = ? AND revoked_at IS NULL AND session_hash != ?
            """,
            (now, user_id, _session_hash(current_session_token)),
        )
        connection.commit()
        return True
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_session_user(
    token: str,
    db_path: Path | None = None,
) -> dict[str, Any] | None:
    if not _SESSION_TOKEN_RE.fullmatch(token or ""):
        return None

    connection = _connect(db_path)
    try:
        row = connection.execute(
            """
            SELECT users.id, users.email, users.created_at
            FROM auth_sessions
            JOIN users ON users.id = auth_sessions.user_id
            WHERE auth_sessions.session_hash = ?
              AND auth_sessions.revoked_at IS NULL
              AND auth_sessions.expires_at > ?
            """,
            (_session_hash(token), int(time.time())),
        ).fetchone()
        return _public_user(row) if row else None
    finally:
        connection.close()


def revoke_session(token: str, db_path: Path | None = None) -> None:
    if not _SESSION_TOKEN_RE.fullmatch(token or ""):
        return

    connection = _connect(db_path)
    try:
        connection.execute(
            """
            UPDATE auth_sessions SET revoked_at = ?
            WHERE session_hash = ? AND revoked_at IS NULL
            """,
            (int(time.time()), _session_hash(token)),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()

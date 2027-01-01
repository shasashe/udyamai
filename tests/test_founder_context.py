import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.services.context_orchestrator import build_context_package
from backend.services.founder_context import (
    GUEST_ANSWER_LIMIT,
    complete_guest_answer,
    get_guest_answer_count,
    load_founder_context,
    release_guest_answer,
    reserve_guest_answer,
    save_conversation,
    save_profile,
)


class FounderContextTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "memory.sqlite3"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_profile_corrections_replace_confirmed_values_and_are_isolated(self):
        save_profile(
            "session-a",
            {"name": "A", "industry": "tailoring", "budget": "8000"},
            db_path=self.db_path,
        )
        save_profile(
            "session-a",
            {"name": "A", "industry": "tailoring", "budget": "12000"},
            db_path=self.db_path,
        )
        save_profile(
            "session-b",
            {"name": "B", "industry": "food processing", "budget": "5000"},
            db_path=self.db_path,
        )

        a = load_founder_context("session-a", db_path=self.db_path)
        b = load_founder_context("session-b", db_path=self.db_path)
        self.assertEqual(a["facts"]["budget"]["value"], "12000")
        self.assertEqual(a["facts"]["industry"]["value"], "tailoring")
        self.assertEqual(a["facts"]["budget"]["status"], "confirmed")
        self.assertEqual(b["facts"]["budget"]["value"], "5000")
        self.assertEqual(b["facts"]["industry"]["value"], "food processing")

    def test_explicit_budget_updates_and_extractive_history_is_scoped(self):
        save_conversation(
            "session-a",
            "default",
            [{"role": "user", "content": "My budget is ₹8,000"}],
            "My budget is ₹8,000",
            db_path=self.db_path,
        )
        save_conversation(
            "session-a",
            "default",
            [{"role": "user", "content": "My budget is ₹12,000"}],
            "My budget is ₹12,000",
            db_path=self.db_path,
        )
        context = load_founder_context("session-a", db_path=self.db_path)
        self.assertEqual(context["facts"]["budget"]["value"], 12000.0)
        self.assertIn("My budget is ₹12,000", context["extractive_summary"]["text"])

    def test_explicit_facts_update_without_promoting_hypotheticals(self):
        save_conversation(
            "session-a",
            "default",
            [{"role": "user", "content": "I know how to tailor dresses."}],
            "I know how to tailor dresses.",
            db_path=self.db_path,
        )
        save_conversation(
            "session-a",
            "default",
            [{"role": "user", "content": "I do not have a sewing machine."}],
            "I do not have a sewing machine.",
            db_path=self.db_path,
        )
        save_conversation(
            "session-a",
            "default",
            [{"role": "user", "content": "What if my budget is ₹5,000?"}],
            "What if my budget is ₹5,000?",
            db_path=self.db_path,
        )
        context = load_founder_context("session-a", db_path=self.db_path)
        self.assertEqual(context["facts"]["skills"]["value"], "tailor dresses")
        self.assertEqual(
            context["facts"]["equipment"]["value"],
            {"item": "a sewing machine", "available": False},
        )
        self.assertNotIn("budget", context["facts"])

    def test_malformed_and_missing_fact_json_does_not_hide_valid_context(self):
        load_founder_context("legacy-session", db_path=self.db_path)
        connection = sqlite3.connect(self.db_path)
        try:
            connection.executemany(
                """
                INSERT INTO founder_facts (
                    session_id, business_id, fact_key, value_json, source,
                    status, confidence, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        "legacy-session", "default", "budget", "0",
                        "legacy", "confirmed", 1.0, "2026-01-01T00:00:00+00:00",
                    ),
                    (
                        "legacy-session", "default", "industry", "{broken",
                        "legacy", "confirmed", 1.0, "2026-01-01T00:00:00+00:00",
                    ),
                    (
                        "legacy-session", "default", "business_idea", "",
                        "legacy", "confirmed", 1.0, "2026-01-01T00:00:00+00:00",
                    ),
                    (
                        "legacy-session", "default", "goal", "null",
                        "legacy", "confirmed", 1.0, "2026-01-01T00:00:00+00:00",
                    ),
                    (
                        "legacy-session", "default", "skills", b"\xff",
                        "legacy", "confirmed", 1.0, "2026-01-01T00:00:00+00:00",
                    ),
                ],
            )
            connection.execute(
                """
                INSERT INTO conversation_messages (
                    session_id, business_id, role, content, message_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "legacy-session",
                    "default",
                    "user",
                    "The legacy conversation remains readable.",
                    "legacy-message",
                    "2026-01-01T00:00:00+00:00",
                ),
            )
            connection.execute(
                """
                INSERT INTO founder_fact_conflicts (
                    account_session_id, guest_session_id, business_id, fact_key,
                    value_json, source, status, confidence, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "legacy-session",
                    "a" * 64,
                    "default",
                    "industry",
                    "{bad-conflict",
                    "legacy",
                    "confirmed",
                    1.0,
                    "2026-01-01T00:00:00+00:00",
                ),
            )
            connection.commit()
        finally:
            connection.close()

        context = load_founder_context(
            "legacy-session",
            "default",
            db_path=self.db_path,
        )
        self.assertEqual(context["facts"]["budget"]["value"], 0)
        self.assertNotIn("industry", context["facts"])
        self.assertNotIn("business_idea", context["facts"])
        self.assertNotIn("goal", context["facts"])
        self.assertEqual(
            context["recent_conversation"][0]["content"],
            "The legacy conversation remains readable.",
        )
        self.assertEqual(
            {item["reason"] for item in context["unavailable_facts"]},
            {"malformed_json", "missing_value"},
        )
        self.assertTrue(context["fact_conflicts"][0]["guest_value_unavailable"])
        self.assertNotIn("guest_value", context["fact_conflicts"][0])

        package = build_context_package(
            "What is my industry?",
            context,
            {},
        )
        self.assertTrue(package["unavailable_founder_facts"])

        connection = sqlite3.connect(self.db_path)
        try:
            stored_values = dict(connection.execute(
                "SELECT fact_key, value_json FROM founder_facts WHERE session_id = ?",
                ("legacy-session",),
            ).fetchall())
        finally:
            connection.close()
        self.assertEqual(stored_values["industry"], "{broken")
        self.assertEqual(stored_values["business_idea"], "")
        self.assertEqual(stored_values["skills"], b"\xff")

    def test_topic_switch_excludes_unrelated_business_facts_and_history(self):
        save_profile(
            "session-a",
            {"industry": "tailoring", "business_idea": "home tailoring"},
            db_path=self.db_path,
        )
        save_conversation(
            "session-a",
            "default",
            [
                {"role": "user", "content": "I make dresses through tailoring."},
                {"role": "user", "content": "I want to start food processing."},
            ],
            "I want to start food processing.",
            db_path=self.db_path,
        )
        context = load_founder_context("session-a", db_path=self.db_path)

        switched = build_context_package(
            "I want to start a food processing business.",
            context,
            {"industry": "tailoring"},
        )
        self.assertTrue(switched["topic_switch"]["detected"])
        self.assertNotIn("industry", switched["founder_profile"])
        self.assertNotIn("business_idea", switched["founder_profile"])
        self.assertEqual(switched["relevant_history"]["recent_conversation"], [])

        same_business = build_context_package(
            "How can I find more customers?",
            context,
            {"industry": "tailoring"},
        )
        self.assertFalse(same_business["topic_switch"]["detected"])
        self.assertFalse(
            any("food processing" in item["content"].lower()
                for item in same_business["relevant_history"]["recent_conversation"])
        )

    def test_failed_reservation_does_not_consume_answer_and_limit_is_atomic(self):
        reserve_guest_answer("session-a", "failed", db_path=self.db_path)
        release_guest_answer("session-a", "failed", db_path=self.db_path)
        self.assertEqual(get_guest_answer_count("session-a", db_path=self.db_path), 0)

        for index in range(GUEST_ANSWER_LIMIT):
            request_id = str(index)
            reserve_guest_answer("session-a", request_id, db_path=self.db_path)
            complete_guest_answer("session-a", request_id, db_path=self.db_path)

        self.assertEqual(
            get_guest_answer_count("session-a", db_path=self.db_path),
            GUEST_ANSWER_LIMIT,
        )
        with self.assertRaises(PermissionError):
            reserve_guest_answer("session-a", "too-many", db_path=self.db_path)


if __name__ == "__main__":
    unittest.main()

"""AI Co-Founder conversations: saving, separation, ownership, deletion and older data."""

import sqlite3
import tempfile
import unittest
import uuid
from functools import partial
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.services import auth, founder_context


class ReplyStub:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"message": {"content": self.content}, "done": True, "done_reason": "stop"}


class ConversationTests(unittest.TestCase):
    PASSWORD = "correct-horse-27"

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "chats.sqlite3"
        self.reply = "Talk to five nearby households first."
        self.error = None
        self.payloads = []
        names = (
            "is_guest_session_unavailable", "invalidate_guest_session", "reserve_guest_answer",
            "complete_guest_answer", "release_guest_answer", "get_active_business_id",
            "get_guest_answer_count", "save_profile", "load_founder_context", "save_conversation",
        )
        self.patches = [patch.object(auth, "MEMORY_DB", self.db_path)] + [
            patch.object(main, name, partial(getattr(founder_context, name), db_path=self.db_path))
            for name in names
        ] + [patch("backend.main.requests.post", side_effect=self.ollama)]
        for item in self.patches:
            item.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def ollama(self, *_args, **kwargs):
        if self.error:
            raise self.error
        self.payloads.append(kwargs["json"])
        return ReplyStub(self.reply)

    def register(self, client, email):
        response = client.post("/api/auth/register", json={"email": email, "password": self.PASSWORD})
        self.assertEqual(response.status_code, 201)

    def say(self, text, conversation, client=None):
        return (client or self.client).post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": text}],
            "user_question": text,
            "conversation_id": conversation,
        })

    def chats(self, client=None):
        return (client or self.client).get("/api/ai/conversations").json()["items"]

    def texts(self, conversation, client=None):
        item = (client or self.client).get(f"/api/ai/conversations/{conversation}").json()["item"]
        return [message["content"] for message in item["messages"]]

    def sent_to_gemma(self):
        return "\n".join(message["content"] for message in self.payloads[-1]["messages"])

    def rows(self, query, *values):
        connection = sqlite3.connect(self.db_path)
        try:
            return connection.execute(query, values).fetchall()
        finally:
            connection.close()

    def test_messages_are_saved_in_order_and_stay_in_their_own_chat(self):
        self.register(self.client, "a@example.in")
        first, second = str(uuid.uuid4()), str(uuid.uuid4())
        for text, chat in (
            ("How do I find customers for zebra lamps?", first), ("What next?", first),
            ("How should I pack glass jars?", second), ("What next?", second), ("What next?", first),
        ):
            self.assertEqual(self.say(text, chat).status_code, 200)
        asked = ["How do I find customers for zebra lamps?", self.reply, "What next?", self.reply,
                 "What next?", self.reply]
        self.assertEqual(self.texts(first), asked)
        self.assertEqual(self.texts(second)[0::2], ["How should I pack glass jars?", "What next?"])
        chats = self.chats()
        self.assertEqual([chat["id"] for chat in chats], [first, second])
        self.assertEqual(chats[1]["title"], "How should I pack glass jars?")

    def test_gemma_sees_only_the_active_chat(self):
        self.register(self.client, "a@example.in")
        first, second = str(uuid.uuid4()), str(uuid.uuid4())
        self.say("My neighbour suggested zebra lamps.", first)
        self.say("What should I do next?", second)
        self.assertNotIn("zebra", self.sent_to_gemma())
        self.say("What should I do next?", first)
        self.assertIn("zebra", self.sent_to_gemma())
        self.assertIn(self.reply, self.sent_to_gemma())

    def test_a_new_chat_still_uses_the_saved_profile(self):
        self.register(self.client, "a@example.in")
        user = self.client.get("/api/auth/me").json()["user"]["id"]
        founder_context.save_profile(
            founder_context.account_session_id(user), {"city": "Udaipur", "industry": "pickles"},
            db_path=self.db_path, update_active_business=False,
        )
        self.say("What should I do next?", str(uuid.uuid4()))
        self.assertIn("Udaipur", self.sent_to_gemma())

    def test_other_accounts_cannot_list_read_continue_or_delete_a_chat(self):
        self.register(self.client, "a@example.in")
        chat = str(uuid.uuid4())
        self.say("My private question", chat)
        with TestClient(main.app) as other:
            self.register(other, "b@example.in")
            self.assertEqual(self.chats(other), [])
            self.assertEqual(other.get(f"/api/ai/conversations/{chat}").status_code, 404)
            self.assertEqual(other.delete(f"/api/ai/conversations/{chat}").status_code, 404)
            self.assertEqual(self.say("Let me in", chat, other).status_code, 404)
        with TestClient(main.app) as guest:
            self.assertEqual(guest.get(f"/api/ai/conversations/{chat}").status_code, 401)
            self.assertEqual(guest.delete(f"/api/ai/conversations/{chat}").status_code, 401)
        self.assertEqual(self.texts(chat), ["My private question", self.reply])

    def test_deleting_one_chat_keeps_the_others_and_clears_its_summary(self):
        self.register(self.client, "a@example.in")
        keep, remove = str(uuid.uuid4()), str(uuid.uuid4())
        self.say("Keep this question", keep)
        self.say("Remove this question", remove)
        self.assertEqual(self.client.delete(f"/api/ai/conversations/{remove}").status_code, 200)
        self.assertEqual([chat["id"] for chat in self.chats()], [keep])
        self.assertEqual(self.texts(keep), ["Keep this question", self.reply])
        self.assertEqual(
            self.rows("SELECT COUNT(*) FROM conversation_messages WHERE conversation_id = ?", remove), [(0,)]
        )
        self.assertNotIn("Remove", str(self.rows("SELECT summary FROM conversation_summaries")))
        self.assertEqual(self.client.delete(f"/api/ai/conversations/{remove}").status_code, 404)

    def test_chats_survive_logout_and_login(self):
        self.register(self.client, "a@example.in")
        chat = str(uuid.uuid4())
        self.say("Remember me", chat)
        self.client.post("/api/auth/logout")
        self.assertEqual(self.client.get("/api/ai/conversations").status_code, 401)
        self.client.post("/api/auth/login", json={"email": "a@example.in", "password": self.PASSWORD})
        self.assertEqual(self.texts(chat), ["Remember me", self.reply])

    def guest_says(self, text, history=(), profile=None):
        return self.client.post("/api/ai/chat", json={
            "messages": [*history, {"role": "user", "content": text}],
            "user_question": text,
            "conversation_id": str(uuid.uuid4()),
            "founder_profile": profile or {},
        })

    def test_guest_chat_is_answered_but_never_saved_or_moved_to_an_account(self):
        response = self.guest_says(
            "My budget is ₹5000 and I sell handmade soap", profile={"name": "Ravi", "location": "Kota"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["guest_answers_used"], 1)
        self.assertIn("Kota", self.sent_to_gemma())
        tables = ("conversations", "conversation_messages", "conversation_summaries",
                  "founder_facts", "active_businesses")
        for table in tables:
            self.assertEqual(self.rows(f"SELECT COUNT(*) FROM {table}"), [(0,)], table)
        self.assertEqual(self.client.get("/api/ai/conversations").status_code, 401)

        self.register(self.client, "a@example.in")
        self.assertEqual(self.chats(), [])
        self.assertEqual(self.client.get("/api/auth/profile").json()["profile"], {})
        self.say("What next?", str(uuid.uuid4()))
        for private in ("soap", "Ravi", "Kota", "5000"):
            self.assertNotIn(private, self.sent_to_gemma())

    def test_guest_follow_up_uses_only_the_messages_sent_with_it(self):
        history = [
            {"role": "user", "content": "My neighbour suggested zebra lamps."},
            {"role": "assistant", "content": "Try a small batch."},
        ]
        self.guest_says("What should I do next?", history)
        self.assertIn("zebra", self.sent_to_gemma())
        self.assertIn("Try a small batch.", self.sent_to_gemma())
        self.guest_says("What should I do next?")
        self.assertNotIn("zebra", self.sent_to_gemma())

    def test_guest_cannot_reach_an_account_chat_by_its_id(self):
        self.register(self.client, "a@example.in")
        chat = str(uuid.uuid4())
        self.say("My private zebra question", chat)
        self.client.post("/api/auth/logout")
        self.assertEqual(self.say("What next?", chat).status_code, 200)
        self.assertNotIn("zebra", self.sent_to_gemma())
        self.assertEqual(self.rows("SELECT COUNT(*) FROM conversation_messages"), [(2,)])

    def test_question_is_kept_when_gemma_fails(self):
        import requests
        self.register(self.client, "a@example.in")
        chat = str(uuid.uuid4())
        self.error = requests.ConnectionError("down")
        self.assertEqual(self.say("Are you there?", chat).status_code, 502)
        self.assertEqual(self.texts(chat), ["Are you there?"])

    def test_failed_guest_question_is_not_counted_or_saved(self):
        import requests
        self.client.get("/api/ai/usage")
        self.error = requests.ConnectionError("down")
        self.assertEqual(self.say("Are you there?", str(uuid.uuid4())).status_code, 502)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM conversation_messages"), [(0,)])
        self.assertEqual(self.client.get("/api/ai/usage").json()["guest_answers_used"], 0)

    def test_plan_requests_never_become_chats(self):
        self.register(self.client, "a@example.in")
        self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": "Return JSON"}], "stateless_workflow": True,
            "conversation_id": str(uuid.uuid4()),
        })
        self.assertEqual(self.chats(), [])

    def test_bad_conversation_id_is_rejected(self):
        self.assertEqual(self.say("Hi", "not-an-id").status_code, 422)

    def test_older_database_gains_chats_by_day_and_loses_nothing(self):
        connection = sqlite3.connect(self.db_path)
        connection.execute(
            "CREATE TABLE conversation_messages (session_id TEXT NOT NULL, business_id TEXT NOT NULL, role TEXT NOT "
            "NULL CHECK(role IN ('user', 'assistant')), content TEXT NOT NULL, message_hash TEXT NOT NULL, created_at "
            "TEXT NOT NULL, PRIMARY KEY(session_id, business_id, message_hash, role))"
        )
        rows = [
            ("s1", "default", "user", "Old question one", "1", "2026-12-26T08:00:00+00:00"),
            ("s1", "default", "assistant", "Old answer one", "2", "2026-12-26T08:00:00+00:00"),
            ("s1", "topic:food", "user", "Old question two", "3", "2026-12-28T08:00:00+00:00"),
            ("s2", "default", "user", "Someone else", "4", "2026-12-26T08:00:00+00:00"),
        ]
        connection.executemany("INSERT INTO conversation_messages VALUES (?, ?, ?, ?, ?, ?)", rows)
        connection.commit()
        connection.close()
        for _ in range(2):
            items, more = founder_context.list_conversations("s1", db_path=self.db_path)
        self.assertEqual([item["title"] for item in items], ["Old question two", "Old question one"])
        self.assertFalse(more)
        older = founder_context.get_conversation("s1", items[1]["id"], self.db_path)
        self.assertEqual([m["content"] for m in older["messages"]], ["Old question one", "Old answer one"])
        self.assertEqual(
            self.rows("SELECT session_id, business_id, role, content, message_hash, created_at "
                      "FROM conversation_messages ORDER BY message_hash"), rows,
        )

    def test_titles_are_short_and_start_with_the_topic(self):
        title = founder_context.conversation_title
        self.assertEqual(title("Hello, how do I find customers?"), "How do I find customers?")
        self.assertTrue(title("I am from Jaipur and I want to start a mango pickle business with a small budget and "
                              "need steps").startswith("Start a mango pickle business"))
        self.assertLessEqual(len(title("word " * 80)), 49)
        self.assertEqual(title("नमस्ते, मुझे अचार बेचना है"), "मुझे अचार बेचना है")


if __name__ == "__main__":
    unittest.main()

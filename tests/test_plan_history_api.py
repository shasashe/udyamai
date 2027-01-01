import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.services import auth


class PlanHistoryApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "plans.sqlite3"
        self.memory_db_patch = patch.object(auth, "MEMORY_DB", self.db_path)
        self.memory_db_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        self.memory_db_patch.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def register(client, email):
        return client.post(
            "/api/auth/register",
            json={"email": email, "password": "correct-horse-27"},
        )

    @staticmethod
    def payload(**overrides):
        value = {
            "workflow": "idea",
            "action": "assessment",
            "inputs": {
                "idea": "Digital products",
                "location": "Jaipur",
                "budget": "10000",
            },
            "state": {
                "result": None,
                "outputInputs": {},
            },
        }
        value.update(overrides)
        return value

    def test_guests_cannot_save_list_change_or_delete_plans(self):
        self.assertEqual(self.client.post("/api/plan/history", json=self.payload()).status_code, 401)
        self.assertEqual(self.client.get("/api/plan/history").status_code, 401)
        self.assertEqual(self.client.put(
            "/api/plan/history/any", json={"inputs": {}, "state": {}}
        ).status_code, 401)
        self.assertEqual(self.client.delete("/api/plan/history/any").status_code, 401)
        self.assertEqual(self.register(self.client, "later@example.in").status_code, 201)
        self.assertEqual(self.client.get("/api/plan/history").json()["items"], [])

    def test_account_plans_round_trip_update_and_delete(self):
        self.assertEqual(
            self.register(self.client, "plan-owner@example.in").status_code,
            201,
        )
        profile_before = self.client.get("/api/auth/profile").json()["profile"]

        created = self.client.post("/api/plan/history", json=self.payload())
        self.assertEqual(created.status_code, 201)
        item = created.json()["item"]
        self.assertEqual(item["workflow"], "idea")
        self.assertEqual(item["inputs"]["budget"], "10000")

        updated_state = {
            "result": {"recommendation": "investigate_before_investing"},
            "outputInputs": {"assessment": item["inputs"]},
        }
        updated = self.client.put(
            f"/api/plan/history/{item['id']}",
            json={"inputs": item["inputs"], "state": updated_state},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            updated.json()["item"]["state"]["result"]["recommendation"],
            "investigate_before_investing",
        )
        self.assertEqual(
            self.client.get("/api/plan/history").json()["items"][0]["id"],
            item["id"],
        )
        self.assertEqual(
            self.client.get("/api/auth/profile").json()["profile"],
            profile_before,
        )

        self.assertEqual(
            self.client.delete(f"/api/plan/history/{item['id']}").status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/plan/history").json()["items"], [])

    def test_accounts_cannot_read_update_or_delete_each_others_plans(self):
        self.assertEqual(
            self.register(self.client, "plan-first@example.in").status_code,
            201,
        )
        item = self.client.post(
            "/api/plan/history",
            json=self.payload(account_id="plan-second@example.in"),
        ).json()["item"]

        other_client = TestClient(main.app)
        try:
            self.assertEqual(
                self.register(other_client, "plan-second@example.in").status_code,
                201,
            )
            self.assertEqual(
                other_client.get("/api/plan/history").json()["items"],
                [],
            )
            update = other_client.put(
                f"/api/plan/history/{item['id']}",
                json={"inputs": item["inputs"], "state": item["state"]},
            )
            self.assertEqual(update.status_code, 404)
            self.assertEqual(
                other_client.delete(f"/api/plan/history/{item['id']}").status_code,
                404,
            )
            self.assertEqual(
                len(self.client.get("/api/plan/history").json()["items"]),
                1,
            )
        finally:
            other_client.close()

    def test_separate_submissions_are_not_overwritten(self):
        self.assertEqual(
            self.register(self.client, "plan-multiple@example.in").status_code,
            201,
        )
        first = self.client.post("/api/plan/history", json=self.payload())
        second = self.client.post(
            "/api/plan/history",
            json=self.payload(inputs={"idea": "Handmade soap"}),
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        items = self.client.get("/api/plan/history").json()["items"]
        self.assertEqual(len(items), 2)
        self.assertNotEqual(items[0]["id"], items[1]["id"])

    def test_history_paginates_without_crossing_owner_scope(self):
        self.assertEqual(
            self.register(self.client, "plan-pages@example.in").status_code,
            201,
        )
        for idea in ("First business", "Second business"):
            self.assertEqual(
                self.client.post(
                    "/api/plan/history",
                    json=self.payload(inputs={"idea": idea}),
                ).status_code,
                201,
            )
        first_page = self.client.get(
            "/api/plan/history",
            params={"limit": 1, "offset": 0},
        ).json()
        second_page = self.client.get(
            "/api/plan/history",
            params={"limit": 1, "offset": 1},
        ).json()
        self.assertEqual(len(first_page["items"]), 1)
        self.assertTrue(first_page["has_more"])
        self.assertEqual(len(second_page["items"]), 1)
        self.assertFalse(second_page["has_more"])
        self.assertNotEqual(
            first_page["items"][0]["id"],
            second_page["items"][0]["id"],
        )

    def test_funding_and_pitch_records_are_separate_and_older_combined_records_stay(self):
        self.assertEqual(self.register(self.client, "plan-split@example.in").status_code, 201)
        for workflow, action, status in (
            ("funding", "assessment", 201), ("pitch", "concisePitch", 201),
            ("funding", "concisePitch", 422), ("funding", "detailedPitch", 422),
            ("pitch", "detailedPitch", 422), ("pitch", "assessment", 422),
        ):
            response = self.client.post(
                "/api/plan/history", json=self.payload(workflow=workflow, action=action)
            )
            self.assertEqual(response.status_code, status, (workflow, action))

        # A record saved before the split keeps everything it held.
        state = {"assessment": {"summary": "a"}, "concisePitch": {"sections": []}, "detailedPitch": {"sections": []}}
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute(
                """INSERT INTO plan_history
                SELECT 'old-combined', session_id, 'funding', 'concisePitch', inputs_json, ?, '2026-01-01T00:00:00+00:00'
                FROM plan_history LIMIT 1""",
                (json.dumps(state),),
            )
        items = self.client.get("/api/plan/history").json()["items"]
        self.assertEqual(len(items), 3)
        old = next(item for item in items if item["id"] == "old-combined")
        self.assertEqual(old["state"], state)

    def test_rejects_unsupported_actions_oversized_and_invalid_json_values(self):
        self.assertEqual(
            self.register(self.client, "plan-invalid@example.in").status_code,
            201,
        )
        invalid_action = self.client.post(
            "/api/plan/history",
            json=self.payload(action="generate"),
        )
        too_large = self.client.post(
            "/api/plan/history",
            json=self.payload(inputs={"idea": "x" * 10_001}),
        )
        invalid_value = self.client.post(
            "/api/plan/history",
            json=self.payload(inputs={"idea": ["unexpected", "list"]}),
        )
        self.assertEqual(invalid_action.status_code, 422)
        self.assertEqual(too_large.status_code, 422)
        self.assertEqual(invalid_value.status_code, 422)


if __name__ == "__main__":
    unittest.main()

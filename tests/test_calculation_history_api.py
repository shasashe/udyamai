import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.services import auth


class CalculationHistoryApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "history.sqlite3"
        self.memory_db_patch = patch.object(auth, "MEMORY_DB", self.db_path)
        self.memory_db_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        self.memory_db_patch.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def register(client, email, password="correct-horse-27"):
        return client.post(
            "/api/auth/register",
            json={"email": email, "password": password},
        )

    def create_calculation(self, client=None, **overrides):
        payload = {
            "calculator_type": "startupBudget",
            "inputs": {"equipment": "15000", "marketing": "7000"},
            "results": {
                "valid": True,
                "oneTimeCosts": 22000,
                "initialInvestment": 22000,
            },
        }
        payload.update(overrides)
        return (client or self.client).post(
            "/api/finance/calculation-history",
            json=payload,
        )

    def test_history_requires_authenticated_session(self):
        self.assertEqual(
            self.client.get("/api/finance/calculation-history").status_code,
            401,
        )
        self.assertEqual(self.create_calculation().status_code, 401)
        self.assertEqual(
            self.client.delete("/api/finance/calculation-history/missing").status_code,
            401,
        )

    def test_saved_history_round_trips_and_filters_by_calculator(self):
        self.assertEqual(
            self.register(self.client, "history@example.in").status_code,
            201,
        )
        saved = self.create_calculation()
        self.assertEqual(saved.status_code, 201)
        item = saved.json()["item"]
        self.assertEqual(item["calculator_type"], "startupBudget")
        self.assertEqual(item["inputs"]["equipment"], "15000")
        self.assertEqual(item["results"]["oneTimeCosts"], 22000)

        history = self.client.get(
            "/api/finance/calculation-history",
            params={"calculator_type": "startupBudget"},
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()["items"], [item])
        self.assertFalse(history.json()["has_more"])

        other_type = self.client.get(
            "/api/finance/calculation-history",
            params={"calculator_type": "profitLoss"},
        )
        self.assertEqual(other_type.json()["items"], [])

        removed = self.client.delete(
            f"/api/finance/calculation-history/{item['id']}"
        )
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.json(), {"success": True})
        self.assertEqual(
            self.client.get("/api/finance/calculation-history").json()["items"],
            [],
        )

    def test_history_isolated_between_accounts_even_with_forged_account_id(self):
        self.assertEqual(
            self.register(self.client, "first@example.in").status_code,
            201,
        )
        first_record = self.create_calculation(
            account_id="another-account",
        ).json()["item"]

        second_client = TestClient(main.app)
        try:
            self.assertEqual(
                self.register(second_client, "second@example.in").status_code,
                201,
            )
            second_history = second_client.get(
                "/api/finance/calculation-history"
            )
            self.assertEqual(second_history.status_code, 200)
            self.assertEqual(second_history.json()["items"], [])
            self.assertEqual(
                second_client.delete(
                    f"/api/finance/calculation-history/{first_record['id']}"
                ).status_code,
                404,
            )
            self.assertEqual(
                len(self.client.get("/api/finance/calculation-history").json()["items"]),
                1,
            )
        finally:
            second_client.close()

    def test_invalid_types_and_incomplete_calculations_are_rejected(self):
        self.assertEqual(
            self.register(self.client, "validation@example.in").status_code,
            201,
        )
        unsupported = self.create_calculation(calculator_type="shopLedger")
        invalid_result = self.create_calculation(
            results={"valid": False, "error": "Incomplete"}
        )
        self.assertEqual(unsupported.status_code, 422)
        self.assertEqual(invalid_result.status_code, 422)

    def test_pagination_is_account_scoped(self):
        self.assertEqual(
            self.register(self.client, "pages@example.in").status_code,
            201,
        )
        for _ in range(3):
            self.assertEqual(self.create_calculation().status_code, 201)

        first_page = self.client.get(
            "/api/finance/calculation-history",
            params={"limit": 2, "offset": 0},
        ).json()
        second_page = self.client.get(
            "/api/finance/calculation-history",
            params={"limit": 2, "offset": 2},
        ).json()
        self.assertEqual(len(first_page["items"]), 2)
        self.assertTrue(first_page["has_more"])
        self.assertEqual(len(second_page["items"]), 1)
        self.assertFalse(second_page["has_more"])


if __name__ == "__main__":
    unittest.main()

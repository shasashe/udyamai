import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from backend import main
from backend.services import auth, founder_context


class AuthApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "auth.sqlite3"
        self.patches = [
            patch.object(auth, "MEMORY_DB", self.db_path),
            patch.object(
                main,
                "is_guest_session_unavailable",
                side_effect=lambda session: founder_context.is_guest_session_unavailable(
                    session, self.db_path
                ),
            ),
            patch.object(
                main,
                "invalidate_guest_session",
                side_effect=lambda session: founder_context.invalidate_guest_session(
                    session, self.db_path
                ),
            ),
            patch.object(
                main,
                "save_profile",
                side_effect=lambda session, profile, business, **kwargs: founder_context.save_profile(
                    session, profile, business, self.db_path, **kwargs
                ),
            ),
            patch.object(
                main,
                "load_founder_context",
                side_effect=lambda session, business="default", recent_limit=8: founder_context.load_founder_context(
                    session, business, recent_limit, self.db_path
                ),
            ),
            patch.object(
                main,
                "get_active_business_id",
                side_effect=lambda session: founder_context.get_active_business_id(
                    session, self.db_path
                ),
            ),
            patch.object(
                main,
                "get_guest_answer_count",
                side_effect=lambda session: founder_context.get_guest_answer_count(
                    session, self.db_path
                ),
            ),
        ]
        for item in self.patches:
            item.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def register(self, client=None, email="founder@example.in", password="correct-horse-27"):
        return (client or self.client).post(
            "/api/auth/register",
            json={"email": email, "password": password},
        )

    def login(self, email="founder@example.in", password="correct-horse-27", client=None):
        return (client or self.client).post(
            "/api/auth/login",
            json={"email": email, "password": password},
        )

    @staticmethod
    def set_guest_cookie(client, token):
        client.cookies.clear()
        client.cookies.set(
            main.SESSION_COOKIE_NAME,
            token,
            domain="testserver.local",
            path="/",
        )

    def test_registration_persists_argon2id_hash_and_starts_session(self):
        response = self.register(email=" Founder@Example.IN ")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["user"]["email"], "founder@example.in")
        self.assertNotIn("password", response.json()["user"])
        self.assertIn("udyamai_session", response.cookies)

        cookie = response.cookies["udyamai_session"]
        connection = sqlite3.connect(self.db_path)
        try:
            user = connection.execute(
                "SELECT email, password_hash FROM users"
            ).fetchone()
            session_hash = connection.execute(
                "SELECT session_hash FROM auth_sessions"
            ).fetchone()[0]
        finally:
            connection.close()

        self.assertEqual(user[0], "founder@example.in")
        self.assertTrue(user[1].startswith("$argon2id$"))
        self.assertTrue(PasswordHasher().verify(user[1], "correct-horse-27"))
        self.assertNotEqual(session_hash, cookie)
        self.assertEqual(
            auth.get_session_user(cookie)["id"],
            response.json()["user"]["id"],
        )

        set_cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", set_cookie)
        self.assertIn("samesite=lax", set_cookie)
        self.assertNotIn("secure", set_cookie)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_auth_cookie_is_secure_over_https(self):
        https_client = TestClient(main.app, base_url="https://testserver")
        try:
            response = self.register(client=https_client)
            self.assertEqual(response.status_code, 201)
            self.assertIn("secure", response.headers["set-cookie"].lower())
            logout = https_client.post("/api/auth/logout")
            guest_cookie = next(
                cookie
                for cookie in logout.headers.get_list("set-cookie")
                if main.SESSION_COOKIE_NAME in cookie
            )
            self.assertIn("httponly", guest_cookie.lower())
            self.assertIn("samesite=lax", guest_cookie.lower())
            self.assertIn("secure", guest_cookie.lower())
        finally:
            https_client.close()

    def test_duplicate_email_is_rejected_case_insensitively(self):
        first = self.register(email="Founder@Example.in")
        duplicate = self.register(email="founder@example.IN")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(
            duplicate.json()["detail"],
            "Unable to register with these details.",
        )

    def test_registration_validates_email_and_password(self):
        invalid_email = self.register(email="not-an-email")
        short_password = self.register(email="other@example.in", password="short")
        self.assertEqual(invalid_email.status_code, 422)
        self.assertEqual(short_password.status_code, 422)
        self.assertFalse(self.db_path.exists())

    def test_login_uses_generic_errors_and_creates_valid_session(self):
        self.assertEqual(self.register().status_code, 201)
        self.client.cookies.clear()

        login = self.login()
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["authenticated"], True)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

        wrong_password = self.login(password="incorrect-password")
        unknown_email = self.login(email="unknown@example.in")
        self.assertEqual(wrong_password.status_code, 401)
        self.assertEqual(unknown_email.status_code, 401)
        self.assertEqual(wrong_password.json(), unknown_email.json())

    def test_password_change_requires_auth_and_revokes_other_sessions(self):
        denied = self.client.post(
            "/api/auth/password",
            json={
                "current_password": "correct-horse-27",
                "new_password": "new-correct-horse-28",
            },
        )
        self.assertEqual(denied.status_code, 401)

        self.assertEqual(self.register().status_code, 201)
        other_client = TestClient(main.app)
        verification_client = TestClient(main.app)
        try:
            self.assertEqual(
                self.login(client=other_client).status_code,
                200,
            )
            wrong_current = self.client.post(
                "/api/auth/password",
                json={
                    "current_password": "wrong-current-password",
                    "new_password": "new-correct-horse-28",
                },
            )
            short_new = self.client.post(
                "/api/auth/password",
                json={
                    "current_password": "correct-horse-27",
                    "new_password": "short",
                },
            )
            same_password = self.client.post(
                "/api/auth/password",
                json={
                    "current_password": "correct-horse-27",
                    "new_password": "correct-horse-27",
                },
            )
            self.assertEqual(wrong_current.status_code, 401)
            self.assertEqual(short_new.status_code, 422)
            self.assertEqual(same_password.status_code, 422)

            changed = self.client.post(
                "/api/auth/password",
                json={
                    "current_password": "correct-horse-27",
                    "new_password": "new-correct-horse-28",
                },
            )
            self.assertEqual(changed.status_code, 200)
            self.assertEqual(changed.headers["cache-control"], "no-store")
            self.assertTrue(changed.json()["other_sessions_revoked"])
            self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
            self.assertEqual(other_client.get("/api/auth/me").status_code, 401)

            self.assertEqual(
                self.login(client=verification_client).status_code,
                401,
            )
            self.assertEqual(
                self.login(
                    password="new-correct-horse-28",
                    client=verification_client,
                ).status_code,
                200,
            )
        finally:
            other_client.close()
            verification_client.close()

    def test_invalid_and_expired_sessions_are_rejected(self):
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.client.cookies.set("udyamai_session", "A" * 43)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

        self.client.cookies.clear()
        registered = self.register()
        token = registered.cookies["udyamai_session"]
        connection = sqlite3.connect(self.db_path)
        try:
            connection.execute(
                "UPDATE auth_sessions SET expires_at = 0 WHERE session_hash = ?",
                (auth._session_hash(token),),
            )
            connection.commit()
        finally:
            connection.close()
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_logout_revokes_session_and_clears_cookie(self):
        registered = self.register()
        token = registered.cookies["udyamai_session"]
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

        logout = self.client.post("/api/auth/logout")
        self.assertEqual(logout.status_code, 200)
        self.assertNotIn("udyamai_session", self.client.cookies)

        replay = TestClient(main.app)
        try:
            replay.cookies.set("udyamai_session", token)
            self.assertEqual(replay.get("/api/auth/me").status_code, 401)
        finally:
            replay.close()

    def test_accounts_are_isolated_by_validated_session(self):
        first = self.register(email="first@example.in")
        first_id = first.json()["user"]["id"]
        second_client = TestClient(main.app)
        try:
            second = self.register(
                client=second_client,
                email="second@example.in",
            )
            self.assertEqual(second.status_code, 201)
            self.assertNotEqual(second.json()["user"]["id"], first_id)
            self.assertEqual(second_client.get("/api/auth/me").json()["user"]["id"],
                             second.json()["user"]["id"])

            unauthenticated = TestClient(main.app)
            try:
                self.assertEqual(unauthenticated.get("/api/auth/me").status_code, 401)
            finally:
                unauthenticated.close()

            self.assertEqual(self.client.get("/api/auth/me").json()["user"]["id"], first_id)
        finally:
            second_client.close()

    def test_login_rate_limit_does_not_disclose_account_existence(self):
        for _ in range(auth.MAX_LOGIN_FAILURES):
            response = self.login(email="unknown@example.in", password="wrong-password")
            self.assertEqual(response.status_code, 401)

        limited = self.login()
        self.assertEqual(limited.status_code, 429)
        self.assertNotIn("email", limited.text.lower())

    def test_guest_usage_remains_independent_of_account_sessions(self):
        self.assertEqual(self.register().status_code, 201)
        usage = self.client.get("/api/ai/usage")
        self.assertEqual(usage.status_code, 200)
        self.assertTrue(usage.json()["authenticated"])
        self.assertFalse(usage.json()["guest_limit_applies"])
        self.assertEqual(usage.json()["claimed_guest_answers_used"], 0)

    def seed_guest(self, client):
        """A guest session with records left over from before guests stopped being saved."""
        guest_token = founder_context.new_session_token()
        guest_id = founder_context.session_key(guest_token)
        founder_context.save_profile(
            guest_id,
            {"name": "Guest Founder", "business_idea": "guest pickles"},
            db_path=self.db_path,
        )
        founder_context.save_conversation(
            guest_id, "default", [{"role": "user", "content": "I make guest pickles."}],
            "I make guest pickles.", db_path=self.db_path,
        )
        founder_context.consume_guest_answer(guest_id, self.db_path)
        self.set_guest_cookie(client, guest_token)
        return guest_token, guest_id

    def assert_no_guest_data(self, response, guest_token, guest_id, client):
        self.assertFalse(response.json()["guest_data_migrated"])
        self.assertEqual(response.json()["claimed_guest_answers_used"], 0)
        self.assertNotEqual(client.cookies[main.SESSION_COOKIE_NAME], guest_token)
        scope = founder_context.account_session_id(response.json()["user"]["id"])
        context = founder_context.load_founder_context(scope, db_path=self.db_path)
        self.assertEqual(context["facts"], {})
        self.assertEqual(context["recent_conversation"], [])
        self.assertIsNone(context["extractive_summary"])
        self.assertIsNone(founder_context.get_active_business_id(scope, self.db_path))
        self.assertEqual(founder_context.get_guest_answer_count(scope, self.db_path), 0)
        self.assertEqual(client.get("/api/auth/profile").json()["profile"], {})
        self.assertFalse(founder_context.is_guest_session_claimed(guest_id, self.db_path))

        stale_guest = TestClient(main.app)
        try:
            self.set_guest_cookie(stale_guest, guest_token)
            self.assertEqual(stale_guest.get("/api/ai/usage").json()["guest_answers_used"], 0)
            self.assertNotEqual(stale_guest.cookies[main.SESSION_COOKIE_NAME], guest_token)
        finally:
            stale_guest.close()

    def test_registration_starts_without_guest_data_and_rotates_cookie(self):
        guest_token, guest_id = self.seed_guest(self.client)
        response = self.register()
        self.assertEqual(response.status_code, 201)
        self.assert_no_guest_data(response, guest_token, guest_id, self.client)

    def test_login_to_an_existing_account_does_not_import_guest_data(self):
        self.assertEqual(self.register().status_code, 201)
        login_client = TestClient(main.app)
        try:
            guest_token, guest_id = self.seed_guest(login_client)
            response = self.login(client=login_client)
            self.assertEqual(response.status_code, 200)
            self.assert_no_guest_data(response, guest_token, guest_id, login_client)
        finally:
            login_client.close()

    def test_existing_active_business_wins_and_guest_selection_is_archived(self):
        registered = self.register()
        account_id = registered.json()["user"]["id"]
        account_scope = founder_context.account_session_id(account_id)
        founder_context.save_profile(
            account_scope,
            {"industry": "retail"},
            business_id="account-retail",
            db_path=self.db_path,
        )

        guest_id = founder_context.session_key(founder_context.new_session_token())
        founder_context.save_profile(
            guest_id,
            {"industry": "food processing"},
            business_id="guest-food",
            db_path=self.db_path,
        )
        founder_context.claim_guest_session(guest_id, account_id, self.db_path)

        self.assertEqual(
            founder_context.get_active_business_id(account_scope, self.db_path),
            "account-retail",
        )
        connection = sqlite3.connect(self.db_path)
        try:
            archived = connection.execute(
                """
                SELECT guest_business_id, guest_industry, guest_business_updated_at
                FROM claimed_guest_sessions WHERE guest_session_id = ?
                """,
                (guest_id,),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(archived[0], "guest-food")
        self.assertEqual(archived[1], "food processing")
        self.assertTrue(archived[2])

    def test_account_facts_win_conflicts_and_repeat_claim_does_not_duplicate(self):
        registered = self.register()
        account_id = registered.json()["user"]["id"]
        account_scope = founder_context.account_session_id(account_id)
        founder_context.save_profile(
            account_scope,
            {"name": "Account Name", "industry": "retail", "budget": "5000"},
            business_id="default",
            db_path=self.db_path,
        )
        founder_context.save_conversation(
            account_scope,
            "default",
            [
                {"role": "user", "content": "Shared note."},
                {"role": "assistant", "content": "Noted."},
            ],
            "Shared note.",
            db_path=self.db_path,
        )
        founder_context.consume_guest_answer(account_scope, self.db_path)

        guest_token = founder_context.new_session_token()
        guest_id = founder_context.session_key(guest_token)
        founder_context.save_profile(
            guest_id,
            {"name": "Guest Name", "industry": "food processing", "budget": "9000"},
            business_id="default",
            db_path=self.db_path,
        )
        founder_context.save_conversation(
            guest_id,
            "default",
            [
                {"role": "user", "content": "Shared note."},
                {"role": "assistant", "content": "Noted."},
                {"role": "user", "content": "Guest-only note."},
            ],
            "Guest-only note.",
            db_path=self.db_path,
        )
        founder_context.consume_guest_answer(guest_id, self.db_path)
        founder_context.consume_guest_answer(guest_id, self.db_path)

        first = founder_context.claim_guest_session(guest_id, account_id, self.db_path)
        second = founder_context.claim_guest_session(guest_id, account_id, self.db_path)
        self.assertFalse(first["already_claimed"])
        self.assertTrue(second["already_claimed"])
        self.assertEqual(first["guest_answers_used"], 3)
        self.assertEqual(second["guest_answers_used"], 3)

        context = founder_context.load_founder_context(
            account_scope,
            "default",
            recent_limit=20,
            db_path=self.db_path,
        )
        self.assertEqual(context["facts"]["name"]["value"], "Account Name")
        self.assertEqual(context["facts"]["industry"]["value"], "retail")
        self.assertEqual(context["facts"]["budget"]["value"], "5000")
        self.assertEqual(
            [message["content"] for message in context["recent_conversation"]].count(
                "Shared note."
            ),
            1,
        )
        self.assertIn("Guest-only note.", [
            message["content"] for message in context["recent_conversation"]
        ])
        self.assertEqual(len(context["fact_conflicts"]), 3)
        self.assertEqual(
            founder_context.get_guest_answer_count(account_scope, self.db_path),
            3,
        )

    def test_concurrent_claims_by_two_accounts_have_one_winner(self):
        first = self.register(email="first-claim@example.in")
        first_id = first.json()["user"]["id"]
        second_client = TestClient(main.app)
        try:
            second = self.register(
                client=second_client,
                email="second-claim@example.in",
            )
            second_id = second.json()["user"]["id"]
        finally:
            second_client.close()

        guest_token = founder_context.new_session_token()
        guest_id = founder_context.session_key(guest_token)
        founder_context.save_profile(
            guest_id,
            {"business_idea": "single owner business"},
            db_path=self.db_path,
        )
        connection = founder_context.connect_founder_database(self.db_path)
        connection.close()

        def claim(user_id):
            try:
                founder_context.claim_guest_session(
                    guest_id,
                    user_id,
                    self.db_path,
                )
                return user_id
            except founder_context.GuestSessionClaimed:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(claim, (first_id, second_id)))

        winners = [user_id for user_id in results if user_id is not None]
        self.assertEqual(len(winners), 1)
        account_scope = founder_context.account_session_id(winners[0])
        other_scope = founder_context.account_session_id(
            second_id if winners[0] == first_id else first_id
        )
        self.assertEqual(
            founder_context.load_founder_context(
                account_scope,
                db_path=self.db_path,
            )["facts"]["business_idea"]["value"],
            "single owner business",
        )
        self.assertNotIn(
            "business_idea",
            founder_context.load_founder_context(
                other_scope,
                db_path=self.db_path,
            )["facts"],
        )

    def test_explicit_profile_update_resolves_conflict(self):
        registered = self.register()
        account_id = registered.json()["user"]["id"]
        account_scope = founder_context.account_session_id(account_id)
        founder_context.save_profile(
            account_scope,
            {"business_idea": "account business"},
            db_path=self.db_path,
        )

        guest_id = founder_context.session_key(founder_context.new_session_token())
        founder_context.save_profile(
            guest_id,
            {"business_idea": "guest business"},
            db_path=self.db_path,
        )
        founder_context.claim_guest_session(guest_id, account_id, self.db_path)

        update = self.client.put(
            "/api/auth/profile",
            json={"profile": {"business_idea": "founder's confirmed update"}},
        )
        self.assertEqual(update.status_code, 200)
        self.assertEqual(update.json()["updated_fields"], ["business_idea"])
        context = founder_context.load_founder_context(
            account_scope,
            db_path=self.db_path,
        )
        self.assertEqual(
            context["facts"]["business_idea"]["value"],
            "founder's confirmed update",
        )
        self.assertEqual(context["fact_conflicts"], [])

        unauthenticated = TestClient(main.app)
        try:
            denied = unauthenticated.put(
                "/api/auth/profile",
                json={"profile": {"business_idea": "unauthorized"}},
            )
            self.assertEqual(denied.status_code, 401)
        finally:
            unauthenticated.close()

    def test_profile_retrieval_requires_auth_and_reports_empty_profile(self):
        denied = self.client.get("/api/auth/profile")
        self.assertEqual(denied.status_code, 401)

        self.assertEqual(self.register().status_code, 201)
        response = self.client.get("/api/auth/profile")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertTrue(response.json()["authenticated"])
        self.assertEqual(response.json()["profile"], {})
        self.assertFalse(response.json()["onboarding_complete"])
        self.assertEqual(
            response.json()["missing_fields"],
            [
                "name",
                "city",
                "state",
                "business_idea",
                "business_stage",
                "budget",
            ],
        )

    def test_profile_isolation_between_accounts(self):
        first = self.register(email="first-profile@example.in")
        first_id = first.json()["user"]["id"]
        second_client = TestClient(main.app)
        try:
            second = self.register(
                client=second_client,
                email="second-profile@example.in",
            )
            second_id = second.json()["user"]["id"]
            founder_context.save_profile(
                founder_context.account_session_id(second_id),
                {"name": "Private Founder", "business_idea": "private business"},
                db_path=self.db_path,
            )

            first_profile = self.client.get("/api/auth/profile").json()["profile"]
            self.assertEqual(first_profile, {})

            self.client.put(
                "/api/auth/profile",
                json={"profile": {"business_idea": "first account business"}},
            )
            second_profile = second_client.get("/api/auth/profile").json()["profile"]
            self.assertEqual(second_profile["name"], "Private Founder")
            self.assertEqual(second_profile["business_idea"], "private business")
            self.assertNotEqual(first_id, second_id)
        finally:
            second_client.close()

    def test_profile_retrieval_uses_account_active_business(self):
        registered = self.register()
        account_scope = founder_context.account_session_id(
            registered.json()["user"]["id"]
        )
        founder_context.save_profile(
            account_scope,
            {"name": "Asha", "business_idea": "tailoring"},
            business_id="tailoring-business",
            db_path=self.db_path,
        )

        response = self.client.get("/api/auth/profile")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["business_id"], "tailoring-business")
        self.assertEqual(response.json()["profile"]["name"], "Asha")
        self.assertEqual(response.json()["profile"]["business_idea"], "tailoring")

    def test_profile_update_and_retrieval_support_onboarding_fields(self):
        self.assertEqual(self.register().status_code, 201)
        updated = self.client.put(
            "/api/auth/profile",
            json={
                "profile": {
                    "name": "Asha",
                    "city": "Patna",
                    "state": "Bihar",
                    "business_idea": "home tailoring",
                    "business_stage": "planning",
                    "budget": 0,
                }
            },
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            updated.json()["updated_fields"],
            ["budget", "business_idea", "business_stage", "city", "name", "state"],
        )

        response = self.client.get("/api/auth/profile")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["onboarding_complete"])
        self.assertEqual(response.json()["missing_fields"], [])
        self.assertEqual(
            response.json()["profile"],
            {
                "name": "Asha",
                "city": "Patna",
                "state": "Bihar",
                "business_idea": "home tailoring",
                "business_stage": "planning",
                "budget": 0,
            },
        )

        context = founder_context.load_founder_context(
            founder_context.account_session_id(
                self.client.get("/api/auth/me").json()["user"]["id"]
            ),
            db_path=self.db_path,
        )
        self.assertEqual(context["facts"]["city"]["value"], "Patna")
        self.assertEqual(context["facts"]["state"]["value"], "Bihar")
        self.assertNotIn("location", context["facts"])
        self.assertEqual(
            main._confirmed_profile_from_context(context)["location"],
            "Patna, Bihar",
        )

    def test_legacy_location_is_preserved_but_does_not_complete_city_or_state(self):
        self.assertEqual(self.register().status_code, 201)
        updated = self.client.put(
            "/api/auth/profile",
            json={"profile": {"location": "Patna, Bihar", "business_idea": "tailoring"}},
        )
        self.assertEqual(updated.status_code, 200)

        profile = self.client.get("/api/auth/profile").json()
        self.assertEqual(profile["profile"]["location"], "Patna, Bihar")
        self.assertNotIn("city", profile["profile"])
        self.assertNotIn("state", profile["profile"])
        self.assertIn("city", profile["missing_fields"])
        self.assertIn("state", profile["missing_fields"])
        self.assertFalse(profile["onboarding_complete"])

    def test_profile_update_rejects_invalid_values(self):
        self.assertEqual(self.register().status_code, 201)
        invalid_profiles = [
            {"city": 12},
            {"state": False},
            {"city": "   "},
            {"state": "X" * 1001},
            {"business_idea": []},
            {"budget": True},
        ]
        for profile in invalid_profiles:
            with self.subTest(profile=profile):
                response = self.client.put(
                    "/api/auth/profile",
                    json={"profile": profile},
                )
                self.assertEqual(response.status_code, 422)

    def test_request_cannot_claim_guest_data_with_a_supplied_session_id(self):
        guest_token = founder_context.new_session_token()
        guest_id = founder_context.session_key(guest_token)
        founder_context.save_profile(
            guest_id,
            {"business_idea": "guest-only business"},
            db_path=self.db_path,
        )

        response = self.client.post(
            "/api/auth/register",
            json={
                "email": "other@example.in",
                "password": "another-correct-password",
                "guest_session_id": guest_id,
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.json()["guest_data_migrated"])
        self.assertFalse(founder_context.is_guest_session_claimed(
            guest_id, self.db_path
        ))
        self.assertEqual(
            founder_context.load_founder_context(
                guest_id, db_path=self.db_path
            )["facts"]["business_idea"]["value"],
            "guest-only business",
        )

    def test_failed_migration_rolls_back_account_and_guest_changes(self):
        guest_token = founder_context.new_session_token()
        guest_id = founder_context.session_key(guest_token)
        founder_context.save_profile(
            guest_id,
            {"business_idea": "preserved guest idea"},
            db_path=self.db_path,
        )
        founder_context.save_conversation(
            guest_id,
            "default",
            [{"role": "user", "content": "Keep this history."}],
            "Keep this history.",
            db_path=self.db_path,
        )
        founder_context.consume_guest_answer(guest_id, self.db_path)
        founder_context.reserve_guest_answer(
            guest_id,
            "pending-before-failure",
            self.db_path,
        )
        connection = sqlite3.connect(self.db_path)
        try:
            connection.execute(
                """
                CREATE TRIGGER reject_account_fact
                BEFORE INSERT ON founder_facts
                WHEN NEW.session_id LIKE 'account:%'
                BEGIN
                    SELECT RAISE(ABORT, 'forced migration failure');
                END
                """
            )
            connection.commit()
        finally:
            connection.close()

        with self.assertRaises(sqlite3.Error):
            auth.register_account(
                "founder@example.in", "correct-horse-27", self.db_path, guest_session_id=guest_id
            )

        connection = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0], 0)
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM claimed_guest_sessions").fetchone()[0],
                0,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM founder_facts WHERE session_id = ?",
                    (guest_id,),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM conversation_messages WHERE session_id = ?",
                    (guest_id,),
                ).fetchone()[0],
                1,
            )
            for table in (
                "conversation_summaries",
                "active_businesses",
                "guest_answer_usage",
                "guest_answer_reservations",
            ):
                self.assertEqual(
                    connection.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE session_id = ?",
                        (guest_id,),
                    ).fetchone()[0],
                    1,
                    table,
                )
        finally:
            connection.close()

    def test_pending_answer_reservation_survives_claim_and_completes_once(self):
        guest_token = founder_context.new_session_token()
        guest_id = founder_context.session_key(guest_token)
        request_id = "in-flight-answer"
        founder_context.reserve_guest_answer(
            guest_id,
            request_id,
            self.db_path,
        )
        registered = self.register()
        self.assertEqual(registered.status_code, 201)
        account_scope = founder_context.account_session_id(
            registered.json()["user"]["id"]
        )
        founder_context.claim_guest_session(
            guest_id, registered.json()["user"]["id"], self.db_path
        )
        connection = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM guest_answer_reservations WHERE session_id = ?",
                    (account_scope,),
                ).fetchone()[0],
                1,
            )
        finally:
            connection.close()

        self.assertEqual(
            founder_context.complete_guest_answer(guest_id, request_id, self.db_path),
            1,
        )
        with self.assertRaises(ValueError):
            founder_context.complete_guest_answer(
                guest_id,
                request_id,
                self.db_path,
            )
        founder_context.save_conversation(
            guest_id,
            "default",
            [{"role": "user", "content": "The in-flight answer is saved."}],
            "The in-flight answer is saved.",
            db_path=self.db_path,
        )
        self.assertEqual(
            founder_context.get_guest_answer_count(account_scope, self.db_path),
            1,
        )
        context = founder_context.load_founder_context(
            account_scope,
            "default",
            db_path=self.db_path,
        )
        self.assertIn(
            "The in-flight answer is saved.",
            [message["content"] for message in context["recent_conversation"]],
        )

    def test_logout_keeps_account_data_private(self):
        registered = self.register()
        self.assertEqual(registered.status_code, 201)
        self.assertEqual(self.client.put(
            "/api/auth/profile", json={"profile": {"business_idea": "private account business"}}
        ).status_code, 200)
        account_scope = founder_context.account_session_id(
            registered.json()["user"]["id"]
        )
        pre_logout_guest_token = self.client.cookies[main.SESSION_COOKIE_NAME]
        pre_logout_guest_id = founder_context.session_key(pre_logout_guest_token)
        founder_context.save_profile(
            pre_logout_guest_id,
            {"goal": "data from the post-login guest session"},
            db_path=self.db_path,
        )

        logout = self.client.post("/api/auth/logout")
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        post_logout_guest_token = self.client.cookies[main.SESSION_COOKIE_NAME]
        post_logout_guest_id = founder_context.session_key(post_logout_guest_token)
        self.assertNotEqual(post_logout_guest_token, pre_logout_guest_token)
        self.assertTrue(
            founder_context.is_guest_session_unavailable(
                pre_logout_guest_id,
                self.db_path,
            )
        )
        self.assertIn("httponly", logout.headers["set-cookie"].lower())
        self.assertIn("samesite=lax", logout.headers["set-cookie"].lower())
        self.assertNotIn("secure", logout.headers["set-cookie"].lower())

        usage = self.client.get("/api/ai/usage").json()
        self.assertFalse(usage["authenticated"])
        self.assertEqual(usage["guest_answers_used"], 0)
        self.assertEqual(
            founder_context.load_founder_context(
                post_logout_guest_id,
                db_path=self.db_path,
            )["facts"],
            {},
        )
        self.assertEqual(
            founder_context.load_founder_context(
                account_scope,
                db_path=self.db_path,
            )["facts"]["business_idea"]["value"],
            "private account business",
        )

        stale_guest = TestClient(main.app)
        try:
            self.set_guest_cookie(stale_guest, pre_logout_guest_token)
            stale_usage = stale_guest.get("/api/ai/usage")
            self.assertEqual(stale_usage.json()["guest_answers_used"], 0)
            self.assertNotEqual(
                stale_guest.cookies[main.SESSION_COOKIE_NAME],
                pre_logout_guest_token,
            )
        finally:
            stale_guest.close()

        stale_claim = TestClient(main.app)
        try:
            self.set_guest_cookie(stale_claim, pre_logout_guest_token)
            login = self.login(client=stale_claim)
            self.assertEqual(login.status_code, 200)
            self.assertFalse(login.json()["guest_data_migrated"])
            self.assertEqual(
                founder_context.load_founder_context(
                    account_scope,
                    db_path=self.db_path,
                )["facts"].get("goal"),
                None,
            )
        finally:
            stale_claim.close()

"""Logging in, by form or basic auth, and the limit on wrong passwords."""
import unittest
import hashlib
import importlib.util
import json
import os
import time
from unittest import mock

from app import app
from app.utils import is_favorite
from tests.helpers import CapsuleTestCase, NOTE_ID, TEST_PASSWORD, basic_auth_header


class TestBasicAuth(CapsuleTestCase):
    def test_requires_login(self):
        self.client.environ_base.pop("HTTP_AUTHORIZATION")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 401)
        self.assertIn("Basic", response.headers["WWW-Authenticate"])

    def test_wrong_password_is_rejected(self):
        self.client.environ_base["HTTP_AUTHORIZATION"] = basic_auth_header(
            app.config["AUTH_USERNAME"], "wrong"
        )
        self.assertEqual(self.client.get("/").status_code, 401)

    def test_wrong_username_is_rejected(self):
        self.client.environ_base["HTTP_AUTHORIZATION"] = basic_auth_header(
            "someone-else", TEST_PASSWORD
        )
        self.assertEqual(self.client.get("/").status_code, 401)

    def test_login_is_required_for_posts_too(self):
        self.client.environ_base.pop("HTTP_AUTHORIZATION")
        response = self.client.post(f"/toggle_favorite/{NOTE_ID}", headers=self.csrf_headers())
        self.assertEqual(response.status_code, 401)
        with app.app_context():
            self.assertFalse(is_favorite(NOTE_ID))

    def test_unset_password_refuses_everything(self):
        saved = app.config["AUTH_PASSWORD"]
        app.config["AUTH_PASSWORD"] = None
        try:
            with self.assertLogs(app.logger, "ERROR"):
                self.assertEqual(self.client.get("/").status_code, 503)
        finally:
            app.config["AUTH_PASSWORD"] = saved


class TestLogin(CapsuleTestCase):
    def anonymous(self):
        # A new client has no cookies and no basic-auth header.
        self.client = app.test_client()

    def log_in(self, password=TEST_PASSWORD, next_url="/"):
        self.client.get("/login")  # sets the CSRF token in the session
        with self.client.session_transaction() as sess:
            token = sess["csrf_token"]
        return self.client.post(
            "/login",
            data={"username": app.config["AUTH_USERNAME"], "password": password,
                  "next": next_url, "csrf_token": token},
        )

    def test_static_files_load_without_login(self):
        # iOS fetches the home-screen icon without the app's cookies. A 401 here is why it showed "C".
        self.anonymous()
        for path in ("/static/icons/icon-180.png", "/static/icons/icon-192.png",
                     "/static/manifest.webmanifest", "/static/css/output.css"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            response.close()

    def test_browser_without_login_is_sent_to_login_page(self):
        self.anonymous()
        response = self.client.get("/focused", headers={"Accept": "text/html"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login?next=/focused", response.headers["Location"])

    def test_login_page_has_autofill_fields(self):
        self.anonymous()
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'autocomplete="current-password"', response.data)
        self.assertIn(b'autocomplete="username"', response.data)

    def test_form_login_sets_session_and_works_without_basic_auth(self):
        self.anonymous()
        response = self.log_in(next_url="/books")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/books")
        self.assertEqual(self.client.get("/books").status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_wrong_password_on_form_is_rejected(self):
        self.anonymous()
        response = self.log_in(password="wrong")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/", headers={"Accept": "text/html"}).status_code, 302)

    def test_login_form_without_csrf_token_is_forbidden(self):
        self.anonymous()
        response = self.client.post(
            "/login", data={"username": app.config["AUTH_USERNAME"], "password": TEST_PASSWORD}
        )
        self.assertEqual(response.status_code, 403)

    def test_login_redirect_only_follows_in_app_paths(self):
        self.anonymous()
        # Browsers drop tabs and line breaks from an address, so "/\t/host" means "//host".
        for evil in ("https://example.com", "//example.com", "/\\example.com",
                     "/\t/example.com", "/\n/example.com", "/\r/example.com"):
            self.anonymous()
            response = self.log_in(next_url=evil)
            self.assertEqual(response.headers["Location"], "/", evil)

    def assert_logged_out(self):
        self.assertEqual(self.client.get("/", headers={"Accept": "text/html"}).status_code, 302)

    def test_changing_the_password_ends_old_sessions(self):
        self.anonymous()
        self.log_in()
        with mock.patch.dict(app.config, AUTH_PASSWORD="a-new-password"):
            self.assert_logged_out()

    def test_changing_the_username_ends_old_sessions(self):
        self.anonymous()
        self.log_in()
        with mock.patch.dict(app.config, AUTH_USERNAME="someone-else"):
            self.assert_logged_out()

    def test_the_session_cookie_does_not_give_away_the_password(self):
        # The cookie is signed, not encrypted: a plain hash in it could be guessed offline.
        self.anonymous()
        self.log_in()
        with self.client.session_transaction() as sess:
            stored = repr(dict(sess))
        self.assertNotIn(TEST_PASSWORD, stored)
        self.assertNotIn(hashlib.sha256(TEST_PASSWORD.encode()).hexdigest(), stored)

    def test_a_session_from_before_the_fingerprint_is_logged_out(self):
        self.anonymous()
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        self.assert_logged_out()

    def test_logout_ends_the_session(self):
        self.anonymous()
        self.log_in()
        response = self.client.post("/logout", headers=self.csrf_headers())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login")
        self.assert_logged_out()

    def test_logout_needs_the_csrf_token(self):
        self.anonymous()
        self.log_in()
        self.assertEqual(self.client.post("/logout").status_code, 403)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_pages_offer_logout(self):
        self.anonymous()
        self.log_in()
        self.assertIn(b'action="/logout"', self.client.get("/").data)
        self.client.post("/logout", headers=self.csrf_headers())
        self.assertNotIn(b'action="/logout"', self.client.get("/login").data)

    def test_basic_auth_still_works_for_scripts(self):
        self.anonymous()
        self.client.environ_base["HTTP_AUTHORIZATION"] = basic_auth_header(
            app.config["AUTH_USERNAME"], TEST_PASSWORD
        )
        self.assertEqual(self.client.get("/digest/today.txt").status_code, 200)


class TestLoginLimit(CapsuleTestCase):
    GUESSER = "203.0.113.7"

    def guess(self, password="wrong", address=GUESSER):
        """One request with basic auth, as a script would send it."""
        return app.test_client().get("/favorites", headers={
            "Authorization": basic_auth_header(app.config["AUTH_USERNAME"], password),
            "Fly-Client-IP": address,
        })

    def form(self, password, address=GUESSER):
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["csrf_token"] = "test-csrf-token"
        return client, client.post("/login", headers={"Fly-Client-IP": address}, data={
            "username": app.config["AUTH_USERNAME"], "password": password, "csrf_token": "test-csrf-token",
        })

    def fail(self, times, **kwargs):
        for _ in range(times):
            self.assertEqual(self.guess(**kwargs).status_code, 401)

    def test_after_ten_wrong_passwords_even_the_right_one_is_refused(self):
        self.fail(10)

        for password in ("wrong", TEST_PASSWORD):
            response = self.guess(password)
            self.assertEqual(response.status_code, 429)
            self.assertTrue(0 < int(response.headers["Retry-After"]) <= 15 * 60)

    def test_nine_wrong_passwords_are_still_allowed(self):
        self.fail(9)

        self.assertEqual(self.guess(TEST_PASSWORD).status_code, 200)

    def test_the_form_and_basic_auth_share_the_count(self):
        self.fail(5)
        for _ in range(5):
            self.assertEqual(self.form("wrong")[1].status_code, 401)

        _, response = self.form(TEST_PASSWORD)

        self.assertEqual(response.status_code, 429)
        self.assertIn(b"Too many wrong passwords", response.data)
        self.assertIn("Retry-After", response.headers)

    def test_other_addresses_are_not_affected(self):
        self.fail(10)

        self.assertEqual(self.guess(TEST_PASSWORD, address="198.51.100.2").status_code, 200)

    def test_an_ipv6_network_counts_as_one_address(self):
        for host in range(10):
            self.fail(1, address=f"2001:db8:1:2::{host}")

        self.assertEqual(self.guess(address="2001:db8:1:2:ffff::1").status_code, 429)
        self.assertEqual(self.guess(address="2001:db8:1:3::1").status_code, 401)

    def test_a_logged_in_browser_stays_in(self):
        client, _ = self.form(TEST_PASSWORD)
        self.fail(10)

        response = client.get("/favorites", headers={"Fly-Client-IP": self.GUESSER})

        self.assertEqual(response.status_code, 200)

    def test_the_block_ends_after_fifteen_minutes(self):
        start = time.time()
        with mock.patch("app.login_limit.time.time", return_value=start):
            self.fail(10)
        with mock.patch("app.login_limit.time.time", return_value=start + 15 * 60 + 1):
            self.assertEqual(self.guess(TEST_PASSWORD).status_code, 200)

    def test_requests_without_a_password_are_not_guesses(self):
        for _ in range(20):
            app.test_client().get("/favorites", headers={"Fly-Client-IP": self.GUESSER})

        self.assertEqual(self.guess(TEST_PASSWORD).status_code, 200)

    def test_the_fly_header_is_ignored_away_from_fly(self):
        with mock.patch.dict(app.config, TRUST_FLY_CLIENT_IP=False):
            for number in range(10):
                self.fail(1, address=f"198.51.100.{number}")

            self.assertEqual(self.guess(address="198.51.100.99").status_code, 429)

    def test_the_file_stays_small(self):
        with mock.patch("app.login_limit.MAX_ADDRESSES", 3):
            for number in range(5):
                self.fail(1, address=f"198.51.100.{number}")

        with open(self.failures_path) as f:
            self.assertEqual(list(json.load(f)), [f"198.51.100.{n}" for n in (2, 3, 4)])


class TestSessionCookie(CapsuleTestCase):
    def test_cookie_is_not_sent_with_requests_from_other_sites(self):
        response = self.client.get("/login")
        self.assertIn("SameSite=Lax", response.headers["Set-Cookie"])

    def test_cookie_needs_https_on_fly_only(self):
        # The dev server is plain http, where a Secure cookie would never come back.
        def config(env):
            spec = importlib.util.spec_from_file_location("fresh_config", "config.py")
            module = importlib.util.module_from_spec(spec)
            with mock.patch.dict(os.environ, env, clear=True):
                spec.loader.exec_module(module)
            return module.Config

        self.assertTrue(config({"FLY_APP_NAME": "capsul"}).SESSION_COOKIE_SECURE)
        self.assertFalse(config({}).SESSION_COOKIE_SECURE)


if __name__ == "__main__":
    unittest.main()

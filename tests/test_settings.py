"""The settings page, and the context view's lengths set there."""
import json
import unittest
from unittest import mock

from app import app
from test_app import CapsuleTestCase
from test_context import TestExtractAndView, in_context


class TestSettingsPage(CapsuleTestCase):
    def save(self, **fields):
        with self.client.session_transaction() as session:
            session["csrf_token"] = "token"
        return self.client.post("/settings", data={"csrf_token": "token", **fields})

    def shown(self, name):
        html = self.client.get("/settings").get_data(as_text=True)
        return html.split(f'name="{name}"')[1].split('value="')[1].split('"')[0]

    def test_starts_at_400(self):
        self.assertEqual(self.shown("context_chars"), "400")
        self.assertEqual(self.shown("context_more_chars"), "400")

    def test_saved_values_stay(self):
        response = self.save(context_chars="900", context_more_chars="1500")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.shown("context_chars"), "900")
        self.assertEqual(self.shown("context_more_chars"), "1500")

    def test_a_value_out_of_range_saves_nothing(self):
        for bad in ("99", "5001", "many", ""):
            response = self.save(context_chars="900", context_more_chars=bad)
            self.assertEqual(response.status_code, 400, bad)
            self.assertEqual(self.shown("context_chars"), "400")

    def test_a_damaged_value_in_the_file_falls_back(self):
        with open(app.config["SETTINGS_FILE"], "w") as f:
            json.dump({"context_chars": "lots", "context_more_chars": 10**9}, f)
        self.assertEqual(self.shown("context_chars"), "400")
        self.assertEqual(self.shown("context_more_chars"), "400")

    def test_saving_needs_the_csrf_token(self):
        self.assertEqual(self.client.post("/settings", data={"context_chars": "900"}).status_code, 403)

    def test_listed_under_more(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('href="/settings"', html)


class TestContextLength(TestExtractAndView):
    """The context view's own fixture, with the lengths taken from the settings."""

    def setUp(self):
        super().setUp()
        self.extract()

    def set_lengths(self, chars, more):
        with open(app.config["SETTINGS_FILE"], "w") as f:
            json.dump({"context_chars": chars, "context_more_chars": more}, f)

    def test_the_lengths_come_from_the_settings(self):
        with mock.patch("app.context.excerpt", return_value=([], False, False)) as excerpt:
            self.set_lengths(700, 1000)
            self.get(in_context("plain") + "&earlier=2&later=1")
        self.assertEqual(excerpt.call_args.kwargs, {"before": 2700, "after": 1700})


# Only the class above is new here; don't run the imported fixture's tests twice.
for name in [n for n in vars(TestExtractAndView) if n.startswith("test_")]:
    setattr(TestContextLength, name, None)
del TestExtractAndView

if __name__ == "__main__":
    unittest.main()

"""The settings page, and the context view's lengths set there."""
import json
import os
import re
import unittest
from datetime import datetime
from unittest import mock
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from app import app
from app.models import get_or_create_digest, get_random_annotations, get_related_annotations
from app.push import send_digest_if_due
from app.utils import toggle_favorite
from test_app import FAVORITE_ID, NOTE_ID, THIRD_BOOK_ID, CapsuleTestCase, PushTestCase, _uid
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

    def test_front_page_and_digest_counts(self):
        self.assertEqual(self.save(front_page_count="5", digest_count="2").status_code, 302)
        with app.test_request_context():
            self.assertEqual(len(get_random_annotations()), 5)
            self.assertEqual(len(get_or_create_digest("2026-03-01")), 2)

    def test_a_digest_already_picked_keeps_its_length(self):
        with app.test_request_context():
            picked = get_or_create_digest("2026-03-01")
        self.save(digest_count="5")
        with app.test_request_context():
            self.assertEqual(get_or_create_digest("2026-03-01"), picked)

    def session_ids(self):
        response = self.client.get("/review")
        return parse_qs(urlsplit(response.location).query)["ids"][0].split(",")

    def test_review_session_size(self):
        self.save(review_session_size="2")
        self.assertEqual(len(self.session_ids()), 2)

    def test_a_session_under_way_keeps_its_length(self):
        ids = self.session_ids()
        self.save(review_session_size="2")
        page = self.client.get("/review", query_string={"ids": ",".join(ids)}).get_data(as_text=True)
        self.assertIn(f"1 of {len(ids)}", page)

    def test_related_highlights_shown(self):
        ranked = [(FAVORITE_ID, ["word"]), (THIRD_BOOK_ID, ["word"])]
        with mock.patch("app.models.related.rank", return_value=ranked):
            for wanted, shown in (("1", 1), ("0", 0), ("3", 2)):
                self.save(related_count=wanted)
                with app.test_request_context():
                    self.assertEqual(len(get_related_annotations(_uid(1))), shown, wanted)

    def html_tag(self, url="/"):
        return re.search(r"<html[^>]*>", self.client.get(url).get_data(as_text=True))[0]

    def test_theme_and_text_size_are_set_on_every_page(self):
        self.assertNotIn("data-theme", self.html_tag())
        self.assertIn('data-text-size="normal"', self.html_tag())
        self.save(theme="dark", text_size="large")
        for url in ("/", "/settings"):
            response = self.client.get(url, headers={"Accept": "text/html"}).get_data(as_text=True)
            self.assertRegex(response, r'<html[^>]* data-theme="dark"[^>]* data-text-size="large"', url)
        self.assertIn("passage-text", self.client.get("/").get_data(as_text=True))

    def test_only_the_listed_choices_and_real_times_are_saved(self):
        for field, bad in (("theme", "pink"), ("text_size", "huge"), ("push_time", "25:00"),
                           ("push_time", "soon"), ("review_session_size", "0"), ("related_count", "-1")):
            self.assertEqual(self.save(**{field: bad}).status_code, 400, (field, bad))
        self.assertFalse(os.path.exists(app.config["SETTINGS_FILE"]))

    def test_the_notification_time_starts_at_the_configured_one(self):
        with mock.patch.dict(app.config, PUSH_TIME="14:00"):
            self.assertEqual(self.shown("push_time"), "14:00")

    def test_listed_under_more(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('href="/settings"', html)


class TestNotificationTime(PushTestCase):
    def test_sent_at_the_time_set_on_the_page(self):
        self.post("/push/subscribe", {"endpoint": "https://push.example/1", "keys": {"p256dh": "k", "auth": "a"}})
        with open(app.config["SETTINGS_FILE"], "w") as f:
            json.dump({"push_time": "18:30"}, f)
        self.assertEqual(self.send_at(18).call_count, 0)
        self.assertEqual(self.send_at(19).call_count, 1)


# Imported for its helpers: don't run its tests a second time.
for name in [n for n in vars(PushTestCase) if n.startswith("test_")]:
    setattr(TestNotificationTime, name, None)
del PushTestCase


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

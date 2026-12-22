"""What holds for the app as a whole: health check, error pages, the navigation bar."""
import unittest
import os
import re
from unittest import mock

from app import app
from tests.helpers import BOOK_TWO, CapsuleTestCase, database_at


class TestHealthCheck(CapsuleTestCase):
    def setUp(self):
        super().setUp()
        self.client.environ_base.pop("HTTP_AUTHORIZATION")

    def test_healthy_without_logging_in(self):
        response = self.client.get("/healthz")
        self.assertEqual((response.status_code, response.data), (200, b"ok"))

    def test_unhealthy_when_the_library_cannot_be_read(self):
        with database_at(os.path.join(self._tmpdir.name, "missing.db")):
            with self.assertLogs(app.logger, "ERROR"):
                response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 503)


class TestErrorPages(CapsuleTestCase):
    BROWSER = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}

    def test_missing_page_links_home(self):
        for url in ("/no-such-page", "/book/999"):
            with self.subTest(url=url):
                response = self.client.get(url, headers=self.BROWSER)
                self.assertEqual(response.status_code, 404)
                self.assertIn(b"Page not found", response.data)
                self.assertIn(b'href="/"', response.data)

    def test_crash_shows_a_page_with_a_link_home(self):
        with mock.patch.dict(app.config, PROPAGATE_EXCEPTIONS=False):
            with mock.patch("app.routes.tags.get_tag_counts", side_effect=RuntimeError("secret detail")):
                with self.assertLogs(app.logger, "ERROR"):
                    response = self.client.get("/tags", headers=self.BROWSER)
        self.assertEqual(response.status_code, 500)
        self.assertIn(b"Something went wrong", response.data)
        self.assertIn(b'href="/"', response.data)
        self.assertNotIn(b"secret detail", response.data)

    def test_other_errors_get_the_page_too(self):
        response = self.client.post("/search", headers=self.BROWSER)
        self.assertEqual(response.status_code, 403)
        self.assertIn(b'href="/"', response.data)

    def test_scripts_keep_the_plain_error(self):
        response = self.client.get("/no-such-page")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b'href="/"', response.data)


class TestNavigation(CapsuleTestCase):
    PRIMARY = ["/", "/books", "/favorites", "/due", "/digest/today", "/search"]
    MORE = ["/freeform", "/highlights_with_notes", "/tags", "/archived", "/trash", "/stats", "/settings"]

    def page(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        nav = re.search(r"<nav[^>]*data-main-nav.*?</nav>", response.get_data(as_text=True), re.S)
        return nav.group(0)

    def current(self, path):
        links = re.findall(r'<a [^>]*aria-current="page"[^>]*>', self.page(path))
        return [re.search(r'href="([^"]+)"', link).group(1) for link in links]

    def test_marks_the_link_to_the_current_page_and_no_other(self):
        for path in self.PRIMARY + self.MORE:
            self.assertEqual(self.current(path), [path], path)

    def test_pages_within_a_section_mark_that_section(self):
        self.assertEqual(self.current(f"/book/{BOOK_TWO}"), ["/books"])
        self.assertEqual(self.current(f"/focused?book_id={BOOK_TWO}"), ["/books"])
        self.assertEqual(self.current(f"/focused?book_id={BOOK_TWO}&archived=1"), ["/archived"])
        self.assertEqual(self.current("/search?q=note"), ["/search"])
        self.assertEqual(self.current("/books?show=other"), ["/books"])

    def test_focused_view_of_all_books_marks_nothing(self):
        self.assertEqual(self.current("/focused"), [])

    def test_less_used_links_are_behind_more(self):
        nav = self.page("/")
        menu = re.search(r"<details.*?</details>", nav, re.S).group(0)
        self.assertEqual(re.findall(r'<a [^>]*href="([^"]+)"', menu), self.MORE)
        self.assertEqual(re.findall(r'<a [^>]*href="([^"]+)"', nav.replace(menu, "")), self.PRIMARY)

    def test_more_is_marked_when_the_current_page_is_inside_it(self):
        self.assertIn("data-current", re.search(r"<summary[^>]*>", self.page("/stats")).group(0))
        self.assertNotIn("data-current", re.search(r"<summary[^>]*>", self.page("/books")).group(0))


if __name__ == "__main__":
    unittest.main()

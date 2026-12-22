"""Push notifications."""
import unittest
import base64
import json
from unittest import mock

from pywebpush import WebPushException

from app import app
from app.push import get_subscription, public_key
from tests.helpers import PushTestCase, SUBSCRIPTION


class TestPush(PushTestCase):
    def test_service_worker_is_public_and_served_from_the_root(self):
        response = app.test_client().get("/sw.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("javascript", response.content_type)
        response.close()

    def test_subscribe_requires_csrf_token_and_valid_body(self):
        self.assertEqual(self.client.post("/push/subscribe", json=SUBSCRIPTION).status_code, 403)
        self.assertEqual(self.post("/push/subscribe", {"endpoint": "http://x"}).status_code, 400)
        self.assertEqual(self.post("/push/subscribe", SUBSCRIPTION).status_code, 204)

    def test_public_key_is_stable(self):
        with app.app_context():
            first = public_key()
            self.assertEqual(public_key(), first)
        self.assertEqual(len(base64.urlsafe_b64decode(first + "=")), 65)

    def test_sends_once_a_day_after_the_send_time(self):
        self.post("/push/subscribe", SUBSCRIPTION)
        self.assertEqual(self.send_at(7).call_count, 0)
        sender = self.send_at(9)
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(json.loads(sender.call_args.kwargs["data"])["url"], "/digest/2026-03-01")
        self.assertEqual(self.send_at(10).call_count, 0)

    def test_failed_send_is_retried(self):
        self.post("/push/subscribe", SUBSCRIPTION)
        with self.assertLogs(app.logger, "ERROR"):
            sender = self.send_at(9, side_effect=OSError("offline"))
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(self.send_at(10).call_count, 1)

    def test_gone_subscription_is_removed(self):
        self.post("/push/subscribe", SUBSCRIPTION)
        gone = WebPushException("gone", response=mock.Mock(status_code=410))
        with self.assertLogs(app.logger, "WARNING"):
            self.send_at(9, side_effect=gone)
        with app.app_context():
            self.assertIsNone(get_subscription(SUBSCRIPTION["endpoint"]))

    def test_subscribing_after_the_send_time_does_not_send_today(self):
        self.send_at(9)
        self.post("/push/subscribe", SUBSCRIPTION)
        self.assertEqual(self.send_at(10).call_count, 0)

    def test_test_notification_and_unsubscribe(self):
        self.assertEqual(self.post("/push/test", SUBSCRIPTION).status_code, 404)
        self.post("/push/subscribe", SUBSCRIPTION)
        with mock.patch("app.push.webpush") as sender:
            self.assertEqual(self.post("/push/test", SUBSCRIPTION).status_code, 204)
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(self.post("/push/unsubscribe", SUBSCRIPTION).status_code, 204)
        self.assertEqual(self.post("/push/test", SUBSCRIPTION).status_code, 404)


if __name__ == "__main__":
    unittest.main()

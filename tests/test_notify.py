"""Fase 8 notifications: best-effort hosted webhook, never breaks callers."""

import json
import os
import unittest
from unittest.mock import patch

from loom.notify import pending_digest, send_notification


class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class SendNotificationTest(unittest.TestCase):
    def test_no_url_configured_is_false(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(send_notification("hello"))

    def test_success_posts_text_and_content(self):
        with patch("urllib.request.urlopen", return_value=_Resp()) as mock:
            self.assertTrue(send_notification("hello team", url="https://hooks.example/x"))
        request = mock.call_args[0][0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["text"], "hello team")
        self.assertEqual(payload["content"], "hello team")

    def test_failure_is_swallowed_as_false(self):
        with patch("urllib.request.urlopen", side_effect=OSError("boom")):
            self.assertFalse(send_notification("hello", url="https://hooks.example/x"))

    def test_env_url_used_when_no_explicit_url(self):
        with patch.dict(os.environ, {"LOOM_NOTIFY_WEBHOOK_URL": "https://hooks.example/env"}), \
                patch("urllib.request.urlopen", return_value=_Resp()) as mock:
            self.assertTrue(send_notification("hi"))
        self.assertEqual(mock.call_args[0][0].full_url, "https://hooks.example/env")

    def test_digest_mentions_ref_count_and_review(self):
        text = pending_digest("octo/demo#7", 3)
        self.assertIn("octo/demo#7", text)
        self.assertIn("3 pending", text)
        self.assertIn("loom review", text)


if __name__ == "__main__":
    unittest.main()

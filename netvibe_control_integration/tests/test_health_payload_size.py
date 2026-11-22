import unittest
from types import SimpleNamespace
from uuid import uuid4

from netvibe_control_integration.health import report_health


class RecordingClient:
    def __init__(self):
        self.calls = []

    def safe_post(self, path, payload):
        self.calls.append((path, payload))
        return SimpleNamespace(ok=True, status_code=201)


class HealthPayloadSizeTests(unittest.TestCase):

    def setUp(self):
        self.environ = {
            "NETVIBE_CONTROL_ENABLED": "true",
            "NETVIBE_CONTROL_APPLICATION_ID": str(uuid4()),
        }
        self.client = RecordingClient()

    def report(self, message):
        return report_health(
            status="HEALTHY",
            message=message,
            environ=self.environ,
            client=self.client,
        )

    def test_ascii_message_is_accepted(self):
        result = self.report("A" * 500)

        self.assertTrue(result.sent)
        self.assertTrue(result.success)
        self.assertEqual(len(self.client.calls), 1)

    def test_hindi_payload_exceeding_limit_is_rejected(self):
        result = self.report("\u0928" * 500)

        self.assertFalse(result.sent)
        self.assertFalse(result.success)
        self.assertEqual(len(self.client.calls), 0)

    def test_cjk_payload_exceeding_limit_is_rejected(self):
        result = self.report("\u754C" * 500)

        self.assertFalse(result.sent)
        self.assertFalse(result.success)
        self.assertEqual(len(self.client.calls), 0)

    def test_emoji_payload_exceeding_limit_is_rejected(self):
        result = self.report("\U0001F600" * 500)

        self.assertFalse(result.sent)
        self.assertFalse(result.success)
        self.assertEqual(len(self.client.calls), 0)

    def test_small_unicode_message_is_accepted(self):
        result = self.report("\u0928\u092e\u0938\u094d\u0924\u0947")

        self.assertTrue(result.sent)
        self.assertTrue(result.success)
        self.assertEqual(len(self.client.calls), 1)


if __name__ == "__main__":
    unittest.main()
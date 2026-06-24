"""Tests for shared secret redaction."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import redact_secrets


class TestRedactSecrets(unittest.TestCase):
    def test_redacts_bearer_tokens(self):
        text = 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345'

        redacted = redact_secrets.redact_text(text)

        self.assertEqual(redacted, 'Authorization: Bearer <redacted>')

    def test_redacts_json_token_fields(self):
        text = '{"ado_token":"aaaaaaaaaaaaaa","pump_token": "bbbbbbbbbbbbbb"}'

        redacted = redact_secrets.redact_text(text)

        self.assertIn('"ado_token":"<redacted>"', redacted)
        self.assertIn('"pump_token": "<redacted>"', redacted)
        self.assertNotIn('aaaaaaaaaaaaaa', redacted)
        self.assertNotIn('bbbbbbbbbbbbbb', redacted)

    def test_leaves_non_secret_text_unchanged(self):
        text = '{"tool_name":"antlia_poll","pr_id":"123"}'

        self.assertEqual(redact_secrets.redact_text(text), text)


if __name__ == '__main__':
    unittest.main()

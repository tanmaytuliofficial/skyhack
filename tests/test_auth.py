"""Unit tests for constant-time auth and secret redaction."""

import unittest

from pc.auth import redact_secret, verify_token


class TestAuth(unittest.TestCase):
    def test_valid_token(self) -> None:
        self.assertTrue(verify_token("abc123secret", "abc123secret"))

    def test_invalid_token_rejected(self) -> None:
        self.assertFalse(verify_token("wrong", "abc123secret"))
        self.assertFalse(verify_token("", "abc123secret"))
        self.assertFalse(verify_token(None, "abc123secret"))

    def test_redaction(self) -> None:
        self.assertEqual(redact_secret("token=mysecretvalue", "mysecretvalue"), "token=[REDACTED]")


if __name__ == "__main__":
    unittest.main()

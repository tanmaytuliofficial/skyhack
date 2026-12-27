"""Unit tests for SafetyGuard allowlists, path traversal blocking, confirmations, and STOP."""

import tempfile
import unittest
from pathlib import Path

from pc.automation.safety import SafetyGuard


class TestSafety(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.approved = self.root / "approved"
        self.approved.mkdir()
        self.guard = SafetyGuard([self.approved], self.root / "audit.jsonl", secret_token="s3cr3t")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_blocks_unregistered_tool(self) -> None:
        res = self.guard.check_tool("arbitrary_shell", {})
        self.assertFalse(res.allowed)

    def test_blocks_path_traversal(self) -> None:
        res = self.guard.check_tool("list_files", {"path": str(self.approved / ".." / "secret")})
        self.assertFalse(res.allowed)

    def test_requires_confirmation_for_delete(self) -> None:
        target = str(self.approved / "file.txt")
        res = self.guard.check_tool("delete_file", {"path": target}, confirmed=False)
        self.assertFalse(res.allowed)
        self.assertTrue(res.requires_confirmation)
        res_ok = self.guard.check_tool("delete_file", {"path": target}, confirmed=True)
        self.assertTrue(res_ok.allowed)

    def test_emergency_stop_blocks_all(self) -> None:
        self.guard.trigger_stop()
        res = self.guard.check_tool("system_status", {})
        self.assertFalse(res.allowed)
        self.guard.clear_stop()
        self.assertTrue(self.guard.check_tool("system_status", {}).allowed)


if __name__ == "__main__":
    unittest.main()

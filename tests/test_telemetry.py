"""Unit tests for real psutil TelemetryCollector."""

import unittest

from pc.telemetry import TelemetryCollector


class TestTelemetry(unittest.TestCase):
    def test_real_telemetry_snapshot(self) -> None:
        col = TelemetryCollector()
        snap = col.snapshot(pi_online=True, pi_device_id="pi-4")
        self.assertGreaterEqual(snap.cpu_percent, 0.0)
        self.assertGreater(snap.ram_total_gb, 0.0)
        self.assertTrue(snap.pi_online)
        self.assertEqual(snap.pi_device_id, "pi-4")


if __name__ == "__main__":
    unittest.main()

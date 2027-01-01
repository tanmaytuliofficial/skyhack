"""Unit tests for v3.2 features: Workflow Recorder (#4), Screen Spotlight (#5), and Live Captions (#8)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pc.memory.database import init_database
from pc.overlay import compute_island_layout
from pc.spotlight import compute_point_spotlight, compute_spotlight_geometry
from pc.workflows import MAX_WORKFLOW_STEPS, WorkflowRecorder, is_recordable_step, normalize_workflow_name
from shared.protocol import MessageType
from shared.schemas import make_message


class TestWorkflowRecorder(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = init_database(Path(self._tmp.name) / "test.db")
        self.wf = WorkflowRecorder(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    def test_normalize_and_filter_meta_steps(self) -> None:
        self.assertEqual(normalize_workflow_name("  Morning_Setup!  "), "morning setup")
        self.assertFalse(is_recordable_step("stop recording"))
        self.assertFalse(is_recordable_step("record workflow foo", "workflow_record"))
        self.assertFalse(is_recordable_step("save workflow"))
        self.assertTrue(is_recordable_step("open youtube", "open_url"))

    def test_record_save_reload_bump_delete(self) -> None:
        ok, _ = self.wf.start_recording("Study Setup!")
        self.assertTrue(ok)
        self.assertTrue(self.wf.is_recording)

        added1, n1 = self.wf.record_step("open chrome", "open_application", "chrome")
        self.assertTrue(added1)
        self.assertEqual(n1, 1)

        added_meta, n_meta = self.wf.record_step("stop recording", "workflow_stop", "")
        self.assertFalse(added_meta)
        self.assertEqual(n_meta, 1)

        added2, n2 = self.wf.record_step("focus mode", "set_mode", "focus")
        self.assertTrue(added2)
        self.assertEqual(n2, 2)

        saved_ok, msg, wf_obj = self.wf.stop_and_save()
        self.assertTrue(saved_ok)
        self.assertIn("2 steps", msg)
        self.assertIsNotNone(wf_obj)

        fetched = self.wf.get_workflow("study setup")
        self.assertIsNotNone(fetched)
        self.assertEqual(len(fetched["steps"]), 2)
        self.assertEqual(fetched["run_count"], 0)

        # Unique substring lookup works
        self.assertIsNotNone(self.wf.get_workflow("study"))

        self.wf.bump_run_count("study setup")
        self.assertEqual(self.wf.get_workflow("study setup")["run_count"], 1)
        self.assertEqual(len(self.wf.list_workflows()), 1)

        self.assertTrue(self.wf.delete_workflow("study setup"))
        self.assertIsNone(self.wf.get_workflow("study setup"))

    def test_empty_discard_and_max_steps_cap(self) -> None:
        self.wf.start_recording("empty wf")
        ok, _, wf_obj = self.wf.stop_and_save()
        self.assertFalse(ok)
        self.assertIsNone(wf_obj)

        self.wf.start_recording("huge wf")
        for i in range(MAX_WORKFLOW_STEPS + 5):
            self.wf.record_step(f"open app {i}", "open_application", f"app{i}")
        self.assertEqual(len(self.wf.recording_steps), MAX_WORKFLOW_STEPS)
        ok_c, _ = self.wf.cancel_recording()
        self.assertTrue(ok_c)
        self.assertFalse(self.wf.is_recording)


class TestScreenSpotlightGeometry(unittest.TestCase):
    def test_clamps_to_screen_edges(self) -> None:
        # Top-left corner overflow clamped safely inside screen
        g_tl = compute_spotlight_geometry(-20, -10, 60, 40, screen_w=1920, screen_h=1080)
        self.assertGreaterEqual(g_tl["win_x"], 4)
        self.assertGreaterEqual(g_tl["win_y"], 4)

        # Bottom-right edge overflow clamped safely inside screen
        g_br = compute_spotlight_geometry(1900, 1060, 80, 50, screen_w=1920, screen_h=1080)
        self.assertLessEqual(g_br["win_x"] + g_br["win_w"], 1920 - 4)
        self.assertLessEqual(g_br["win_y"] + g_br["win_h"], 1080 - 4)

    def test_point_spotlight_centering(self) -> None:
        x, y, w, h = compute_point_spotlight(500, 300, box_w=100, box_h=50)
        self.assertEqual((x, y, w, h), (450, 275, 100, 50))


class TestLiveCaptionsProtocol(unittest.TestCase):
    def test_live_caption_message_type(self) -> None:
        msg = make_message(MessageType.LIVE_CAPTION, {"text": "open youtube", "final": False})
        self.assertEqual(msg["type"], "live_caption")
        self.assertEqual(msg["payload"]["text"], "open youtube")

    def test_island_layout_compact_and_expanded(self) -> None:
        short = compute_island_layout("Listening...")
        self.assertFalse(short["expanded"])
        self.assertEqual(short["height"], 54)

        long_ans = "Saved workflow 'morning setup' with 4 steps and verified ready for instant replay."
        exp = compute_island_layout(long_ans)
        self.assertTrue(exp["expanded"])
        self.assertGreater(exp["height"], 70)
        self.assertGreaterEqual(len(exp["lines"]), 2)


if __name__ == "__main__":
    unittest.main()

"""Unit tests for SKYDIVE shared protocol and Pydantic schemas."""

import unittest

from shared.protocol import MessageType
from shared.schemas import AudioLevelPayload, Envelope, make_message


class TestProtocol(unittest.TestCase):
    def test_envelope_roundtrip(self) -> None:
        raw = make_message(MessageType.HEARTBEAT, {"ts": 123.4}, source="pi", seq=7)
        env = Envelope.model_validate(raw)
        self.assertEqual(env.type, MessageType.HEARTBEAT)
        self.assertEqual(env.source, "pi")
        self.assertEqual(env.seq, 7)

    def test_audio_level_bounds(self) -> None:
        lvl = AudioLevelPayload(rms=0.25, peak=0.8, is_speech=True, seq=1)
        self.assertTrue(lvl.is_speech)
        with self.assertRaises(Exception):
            AudioLevelPayload(rms=1.5)


if __name__ == "__main__":
    unittest.main()

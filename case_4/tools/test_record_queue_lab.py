"""Run explicitly with the project and agent requirements installed."""
import json
import unittest
from unittest.mock import patch

from tools.record_queue_lab import record, OUT


class TestRecording(unittest.TestCase):
    def test_replay(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            saved = json.loads(OUT.read_text())
            self.assertEqual(record(saved["revision"]), saved)

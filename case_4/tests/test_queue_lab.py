import json
import unittest
from pathlib import Path


class TestQueueLab(unittest.TestCase):
    def test_published_balance(self):
        path = Path(__file__).resolve().parents[1] / "frontend/labs/data/queue-results.json"
        saved = json.loads(path.read_text())
        for key in ("agent", "worker"):
            rows = saved[key]["frames"]
            self.assertEqual([r["waiting"] for r in rows], [1, 2, 2, 1, 0])
            self.assertTrue(all(r["waiting"] + r["confirmed"] == r["created"] for r in rows))
            self.assertEqual(rows[-1]["attempts"], 3)
        self.assertNotIn("chat_id", json.dumps(saved))
        self.assertNotIn("batch_id", json.dumps(saved))

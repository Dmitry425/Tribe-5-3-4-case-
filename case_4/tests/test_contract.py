import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from alerting.preview import transitions
from contracts.v1.models import Error, Topology
from mock_api.app import create_app
from tools.export_contract import CONTRACT


class ContractTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2025, 1, 1, 4, 1, tzinfo=timezone.utc)
        self.api = TestClient(create_app(lambda: self.now), base_url="http://test/api/v1/")
        self.addCleanup(self.api.close)
        self.batch = json.loads((CONTRACT / "examples/batch.json").read_text(encoding="utf-8"))
        self.sim = {"Authorization": "Bearer demo-sim"}
        self.worker = {"Authorization": "Bearer demo-alerts"}
        self.admin = {"Authorization": "Bearer demo-admin"}
        self.window = {"start": "2025-01-01T04:00:00Z", "end": "2025-01-01T04:01:01Z"}

    def post(self, body=None):
        return self.api.post("metrics/batches", json=body or self.batch, headers=self.sim)

    def test_atomic_replay_concurrent(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.post().json()["result"], range(8)))
        self.assertEqual(results.count("accepted"), 1)
        self.assertEqual(results.count("duplicate"), 7)
        self.assertEqual(len(self.api.get("objects/vm-sim.api/history", params=self.window).json()["items"]), 2)
        self.assertEqual(len(self.api.get("events", headers=self.worker, params={"after": 6}).json()["items"]), 2)

    def test_changed_batch_and_reused_timestamp(self):
        self.assertEqual(self.post().status_code, 200)
        self.batch["samples"][0]["cpu_pct"] = 40
        self.assertEqual(self.post().json()["code"], "batch_conflict")
        self.batch["batch_id"] = str(uuid4())
        self.assertEqual(self.post().json()["code"], "sample_conflict")

    def test_atomic_rejection_and_permissions(self):
        for oid, expected in (("vm-a.web-check", 403), ("vm-sim.missing", 404), ("dc-a", 422)):
            with self.subTest(oid=oid):
                altered = deepcopy(self.batch)
                altered["samples"][1]["object_id"] = oid
                result = self.post(altered)
                self.assertEqual(result.status_code, expected)
                Error.model_validate(result.json())
                self.assertIsNone(self.api.get("objects/vm-sim.api/latest").json()["sample"])
        self.assertEqual(self.api.get("events").status_code, 401)
        self.assertEqual(self.api.get("events", headers=self.sim).status_code, 403)
        self.assertEqual(self.api.post("metrics/batches", json=self.batch, headers=self.worker).status_code, 403)

    def test_bad_values(self):
        for field, value in (("cpu_pct", -1), ("cpu_pct", 101), ("memory_used_bytes", -1),
                             ("observed_at", "2025-01-01T04:00:00"), ("observed_at", 10),
                             ("observed_at", "2025-01-01T05:00:00Z"), ("runtime_state", "stopped"),
                             ("cpu_pct", "0")):
            with self.subTest(field=field, value=value):
                invalid = deepcopy(self.batch)
                invalid["samples"][0][field] = value
                response = self.post(invalid)
                self.assertEqual(response.status_code, 422)
                Error.model_validate(response.json())

    def test_history_cursor_bounds_and_late_sample(self):
        self.batch["samples"].reverse()
        self.assertEqual(self.post().status_code, 200)
        path = "objects/vm-sim.api/history"
        first = self.api.get(path, params={**self.window, "limit": 1}).json()
        self.assertEqual(first["items"][0]["cpu_pct"], 0)
        second = self.api.get(path, params={**self.window, "after": first["next_after"]}).json()
        self.assertIsNone(second["next_after"])
        self.assertEqual(second["items"][0]["cpu_pct"], 93)
        self.assertEqual(self.api.get("objects/vm-sim.api/latest").json()["sample"], second["items"][0])
        last_excluded = self.api.get(path, params={**self.window, "end": second["items"][0]["observed_at"]})
        self.assertEqual(len(last_excluded.json()["items"]), 1)
        for patch in ({"end": self.window["start"]}, {"start": "2024-01-01T00:00:00Z"},
                      {"after": "2025-01-01"}, {"limit": 501}):
            self.assertEqual(self.api.get(path, params={**self.window, **patch}).status_code, 422)

    def test_feed_cursor(self):
        self.post()
        cursor = 0
        seq = []
        while True:
            page = self.api.get("events", headers=self.worker, params={"after": cursor, "limit": 3}).json()
            if not page["items"]:
                self.assertEqual(page["next_cursor"], cursor)
                break
            seq.extend(e["sequence"] for e in page["items"])
            cursor = page["next_cursor"]
        self.assertEqual(seq, list(range(1, 9)))
        self.assertEqual(self.api.get("events?after=99", headers=self.worker).status_code, 409)

    def test_freshness_threshold_and_empty(self):
        for obj, status in (("vm-b.echo", "high_cpu"), ("vm-sim.empty", "no_data"),
                            ("vm-sim.stopped", "stopped"), ("vm-sim.stale", "no_data")):
            self.assertEqual(self.api.get(f"objects/{obj}/latest").json()["status"], status)
        self.now += timedelta(seconds=21)
        stale = self.api.get("objects/vm-b.echo/latest").json()
        self.assertEqual(stale["status"], "no_data")
        self.assertEqual(stale["sample"]["cpu_pct"], 91)

    def test_settings_and_registration(self):
        path = "sources/sim/settings"
        self.assertEqual(self.api.put(path, json={"interval_seconds": 60}, headers=self.sim).status_code, 403)
        self.assertEqual(self.api.put(path, json={"interval_seconds": 9}, headers=self.admin).status_code, 422)
        self.assertEqual(self.api.put(path, json={"interval_seconds": 1800}, headers=self.admin).status_code, 200)
        self.assertEqual(self.api.get(path, headers=self.sim).json()["interval_seconds"], 1800)
        path = "sources/sim/containers/vm-sim.test"
        for name in ("Тест", "Новое имя"):
            obj = self.api.put(path, json={"name": name}, headers=self.sim).json()
            self.assertEqual((obj["parent_id"], obj["name"]), ("vm-sim", name))
        self.assertEqual(self.api.put("sources/sim/containers/vm-b.echo", json={"name": "X"},
                                      headers=self.sim).status_code, 422)
        self.batch["samples"][0]["object_id"] = "vm-sim.test"
        self.assertEqual(self.post().status_code, 200)

    def test_export_and_error_match_external_examples(self):
        raw = self.api.get("integrations/netdoc/topology").json()
        self.assertEqual(raw, json.loads((CONTRACT / "examples/topology.json").read_text(encoding="utf-8")))
        Topology.model_validate(raw)
        objects = {o["id"]: o for o in self.api.get("objects").json()["items"]}
        for service in raw["services"]:
            self.assertEqual(objects[service["id"]]["parent_id"], service["host_id"])
        error = self.api.get("objects/absent/latest")
        self.assertEqual(error.status_code, 404)
        self.assertEqual(error.json(), json.loads((CONTRACT / "examples/error.json").read_text(encoding="utf-8")))

    def test_alert_rule_recovery_and_late_sample(self):
        samples = self.batch["samples"]
        template = samples[0]
        events = []
        for second, cpu in ((0, 0), (1, 85), (2, 99), (3, None), (1, 20), (4, 40), (5, 85)):
            stamp = (self.now + timedelta(seconds=second)).isoformat()
            events.append({"sample": {**template, "observed_at": stamp, "cpu_pct": cpu}})
        self.assertEqual([action for action, _ in transitions(events, "vm-sim.api")],
                         ["OPEN", "RECOVERED", "OPEN"])

    def test_dev_cors(self):
        headers = {"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"}
        response = self.api.options("objects", headers=headers)
        self.assertEqual(response.headers["access-control-allow-origin"], headers["Origin"])

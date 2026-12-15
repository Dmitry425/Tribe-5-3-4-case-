import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.main import app
from backend.models import Base, Batch, Object, Sample, Source
from backend.security import hash_token
from contracts.v1.models import Error


NOW = datetime(2025, 1, 1, 4, 1, tzinfo=timezone.utc)
APP_ID = "vm-a.app"
AGENT_A_TOKEN = "test-agent-a"
AGENT_B_TOKEN = "test-agent-b"
CONTRACT = Path(__file__).resolve().parents[1] / "contracts" / "v1"


class ReadApiTestCase(unittest.TestCase):
    def setUp(self):
        test_url = os.getenv("ZUNAMI_READ_TEST_DATABASE_URL")
        if test_url:
            engine = create_engine(test_url)
        else:
            engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        connection = engine.connect()
        self.addCleanup(connection.close)
        transaction = connection.begin()
        self.addCleanup(transaction.rollback)
        if test_url:
            connection.execute(text("SET LOCAL TIME ZONE 'Asia/Vladivostok'"))
        else:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            Base.metadata.create_all(connection)

        self.db = Session(connection)
        self.addCleanup(self.db.close)

        def test_db():
            with Session(connection) as session:
                yield session

        self.enterContext(patch.dict(app.dependency_overrides, {get_db: test_db}))
        self.client = TestClient(app, base_url="http://test/api/v1/objects/")
        self.addCleanup(self.client.close)

    def get_objects(self):
        response = self.client.get("http://test/api/v1/objects", follow_redirects=False)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "application/json")
        return response.json()


class ObjectsApiTest(ReadApiTestCase):
    def test_empty_catalog(self):
        self.assertEqual(self.get_objects(), {"items": []})

    def test_two_datacenters_match_published_inventory(self):
        expected = json.loads((CONTRACT / "examples/responses.json").read_text(encoding="utf-8"))["objects"]
        for kind in ("datacenter", "rack", "server", "vm", "container"):
            for item in reversed(expected["items"]):
                if item["kind"] == kind:
                    self.db.add(Object(id=item["id"], kind=kind, name=item["name"], parent_id=item["parent_id"]))
            self.db.flush()
        for vm_id, source_id in (("vm-a", "agent-a"), ("vm-b", "agent-b"), ("vm-sim", "sim")):
            self.db.add(Source(
                id=source_id,
                vm_id=vm_id,
                interval_seconds=10,
                credential_hash=hash_token(f"test-token-{source_id}"),
            ))
        self.db.commit()
        self.assertEqual(self.get_objects(), expected)

        self.db.delete(self.db.get(Source, "agent-b"))
        self.db.get(Object, "vm-b.echo").name = "Новое имя"
        self.db.commit()
        items = {item["id"]: item for item in self.get_objects()["items"]}
        self.assertIsNone(items["vm-b"]["source_id"])
        self.assertIsNone(items["vm-b.echo"]["source_id"])
        self.assertEqual(items["vm-b.echo"]["name"], "Новое имя")

    def test_invalid_stored_name_is_a_server_error(self):
        self.db.add(Object(id="invalid-name", kind="datacenter", name=" ", parent_id=None))
        self.db.commit()
        with (
            patch.dict(os.environ, {
                "DB_PASSWORD": "test-db-password",
                "WORKER_TOKEN": "test-worker",
                "OPERATOR_TOKEN": "test-operator",
            }),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            response = client.get("/api/v1/objects")
        self.assertEqual(response.status_code, 500)


class ReadApiTest(ReadApiTestCase):
    def setUp(self):
        super().setUp()
        for key, kind, parent in (
            ("dc", "datacenter", None), ("rack", "rack", "dc"), ("host", "server", "rack"),
            ("vm-a", "vm", "host"), (APP_ID, "container", "vm-a"), ("vm-b", "vm", "host"),
        ):
            self.db.add(Object(id=key, kind=kind, name=key, parent_id=parent))
            self.db.flush()
        self.db.add_all([
            Source(
                id="agent-a",
                vm_id="vm-a",
                interval_seconds=10,
                credential_hash=hash_token(AGENT_A_TOKEN),
            ),
            Source(
                id="agent-b",
                vm_id="vm-b",
                interval_seconds=60,
                credential_hash=hash_token(AGENT_B_TOKEN),
            ),
        ])
        self.db.commit()
        clock_patch = patch("backend.read_api.datetime", wraps=datetime)
        self.clock = clock_patch.start()
        self.addCleanup(clock_patch.stop)
        self.clock.now.return_value = NOW
        self.window = {"start": (NOW - timedelta(hours=1)).isoformat(), "end": (NOW + timedelta(hours=1)).isoformat()}

    def add_samples(self, times, *, object_id=APP_ID, cpu=15, memory=10, state="running", received_at=NOW):
        batch_id = uuid4()
        source_id = "agent-b" if object_id == "vm-b" else "agent-a"
        self.db.add(Batch(batch_id=batch_id, source_id=source_id, sample_count=len(times),
                          payload_hash="test-hash", received_at=received_at))
        self.db.flush()
        self.db.add_all([
            Sample(batch_id=batch_id, source_id=source_id, object_id=object_id, observed_at=stamp,
                   runtime_state=state, cpu_pct=cpu, memory_used_bytes=memory)
            for stamp in times
        ])
        self.db.commit()

    def get_latest(self, object_id=APP_ID):
        response = self.client.get(f"{object_id}/latest")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def get_history(self, object_id=APP_ID, **params):
        response = self.client.get(f"{object_id}/history", params={**self.window, **params})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def assert_error(self, response, status, code, fields=()):
        self.assertEqual(response.status_code, status, response.text)
        error = Error.model_validate(response.json())
        self.assertEqual(error.code, code)
        self.assertTrue(error.message)
        self.assertCountEqual([issue.field for issue in error.details], fields)
        self.assertTrue(all(issue.message for issue in error.details))

    def test_openapi_matches_published_operations(self):
        actual = app.openapi()
        contract = json.loads((CONTRACT / "openapi.json").read_text(encoding="utf-8"))
        paths = (
            "/healthz",
            "/api/v1/objects",
            "/api/v1/objects/{object_id}/latest",
            "/api/v1/objects/{object_id}/history",
        )
        for path in paths:
            self.assertEqual(actual["paths"][path], contract["paths"][path])
        models = (
            "Health", "Inventory", "InfraObject", "Latest", "HistoryPage",
            "Sample", "Error", "Issue",
        )
        for model in models:
            self.assertEqual(actual["components"]["schemas"][model], contract["components"]["schemas"][model])

    def test_catalog_object_can_be_used_to_read_metrics(self):
        self.add_samples([NOW])
        items = {item["id"]: item for item in self.get_objects()["items"]}
        container = items[APP_ID]
        self.assertEqual(container["source_id"], "agent-a")
        self.assertEqual(items[container["parent_id"]]["source_id"], "agent-a")

        latest = self.get_latest(container["id"])
        history = self.get_history(container["id"])
        self.assertEqual(latest["sample"]["object_id"], container["id"])
        self.assertEqual(history["items"], [latest["sample"]])

    def test_read_access_does_not_depend_on_credentials(self):
        worker_token = "test-worker"
        operator_token = "test-operator"
        self.enterContext(patch.dict(os.environ, {
            "WORKER_TOKEN": worker_token,
            "OPERATOR_TOKEN": operator_token,
        }))
        self.add_samples([NOW])
        credentials = (
            ("unknown", "Bearer unknown-token"),
            ("malformed", "Bearer"),
            ("owner", f"Bearer {AGENT_A_TOKEN}"),
            ("other agent", f"Bearer {AGENT_B_TOKEN}"),
            ("worker", f"Bearer {worker_token}"),
            ("operator", f"Bearer {operator_token}"),
        )
        requests = (
            ("http://test/api/v1/objects", {}),
            (f"{APP_ID}/latest", {}),
            (f"{APP_ID}/history", self.window),
        )
        for path, params in requests:
            anonymous = self.client.get(path, params=params)
            self.assertEqual(anonymous.status_code, 200, anonymous.text)
            self.assertNotIn("WWW-Authenticate", anonymous.headers)
            for identity, authorization in credentials:
                with self.subTest(path=path, identity=identity):
                    headers = {"Authorization": authorization}
                    response = self.client.get(path, params=params, headers=headers)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json(), anonymous.json())
                    self.assertNotIn("WWW-Authenticate", response.headers)

    def test_object_errors_on_both_routes(self):
        expected = json.loads((CONTRACT / "examples/error.json").read_text(encoding="utf-8"))
        for route in ("latest", "history"):
            params = self.window if route == "history" else {}
            with self.subTest(route=route):
                response = self.client.get(f"absent/{route}", params=params)
                self.assert_error(response, 404, "object_unknown")
                self.assertEqual(response.json(), expected)
                for key in ("dc", "rack", "host"):
                    self.assert_error(self.client.get(f"{key}/{route}", params=params), 422, "not_measurable")
                self.assert_error(self.client.get(f"Bad!/{route}", params=params),
                                  422, "validation_error", ["path.object_id"])

    def test_empty_vm_and_container_use_their_source(self):
        for key, interval in (("vm-a", 10), (APP_ID, 10), ("vm-b", 60)):
            self.assertEqual(self.get_latest(key), {
                "object_id": key, "status": "no_data", "interval_seconds": interval, "sample": None,
            })
            self.assertEqual(self.get_history(key), {"items": [], "next_after": None})

    def test_latest_without_configured_source(self):
        self.db.add(Object(id="unbound", name="VM", kind="vm", parent_id="host"))
        self.db.commit()
        self.assert_error(self.client.get("unbound/latest"), 404, "source_unknown")

    def test_fresh_status_and_nullable_measurements(self):
        cases = (
            (0, None, "running", "ok"), (84.999, None, "running", "ok"), (85, 0, "running", "high_cpu"),
            (100, None, "running", "high_cpu"), (None, 0, "running", "ok"),
            (None, None, "running", "no_data"), (None, None, "stopped", "stopped"),
        )
        for i, (cpu, memory, state, expected) in enumerate(cases):
            with self.subTest(cpu=cpu, memory=memory, state=state):
                stamp = NOW - timedelta(seconds=1) + timedelta(microseconds=i)
                self.add_samples([stamp], cpu=cpu, memory=memory, state=state)
                self.assertEqual(self.get_latest(), {
                    "object_id": APP_ID, "interval_seconds": 10, "status": expected,
                    "sample": {"object_id": APP_ID, "observed_at": stamp.isoformat().replace("+00:00", "Z"),
                               "runtime_state": state, "cpu_pct": cpu, "memory_used_bytes": memory},
                })

    def test_stale_boundary_and_current_interval(self):
        for key, state, cpu, fresh in ((APP_ID, "stopped", None, "stopped"), ("vm-a", "running", 85, "high_cpu")):
            self.add_samples([NOW], object_id=key, state=state, cpu=cpu, memory=None)
            self.clock.now.return_value = NOW + timedelta(seconds=20)
            on_boundary = self.get_latest(key)
            self.assertEqual(on_boundary["status"], fresh)
            self.clock.now.return_value += timedelta(microseconds=1)
            self.assertEqual(self.get_latest(key), {**on_boundary, "status": "no_data"})
        self.db.get(Source, "agent-a").interval_seconds = 11
        self.db.commit()
        self.assertEqual(self.get_latest(APP_ID)["status"], "stopped")
        self.assertEqual(self.get_latest(APP_ID)["interval_seconds"], 11)

    def test_late_batch_uses_measurement_time(self):
        self.add_samples([NOW], cpu=85)
        newest = self.get_latest()
        self.add_samples([NOW - timedelta(seconds=5)], cpu=20, received_at=NOW + timedelta(seconds=3))
        self.add_samples([NOW + timedelta(seconds=1)], object_id="vm-b", cpu=99)
        self.assertEqual(self.get_latest(), newest)
        page = self.get_history()
        self.assertEqual([point["cpu_pct"] for point in page["items"]], [20, 85])
        self.assertEqual(page["items"][-1], newest["sample"])

    def test_window_boundaries_and_cursor_outside_window(self):
        end = NOW + timedelta(days=31)
        tick = timedelta(microseconds=1)
        self.add_samples([NOW - tick, NOW, end - tick, end])
        window = {"start": NOW.isoformat(), "end": end.isoformat()}
        full = self.get_history(**window)
        self.assertEqual([datetime.fromisoformat(p["observed_at"]) for p in full["items"]], [NOW, end - tick])
        self.assertIsNone(full["next_after"])
        self.assertEqual(self.get_history(**window, after=(NOW - tick).isoformat()), full)
        self.assertEqual(self.get_history(**window, after=NOW.isoformat())["items"], full["items"][1:])
        self.assertEqual(self.get_history(**window, after=end.isoformat()), {"items": [], "next_after": None})

    def test_invalid_ranges(self):
        for end in (NOW, NOW - timedelta(microseconds=1), NOW + timedelta(days=31, microseconds=1)):
            with self.subTest(end=end):
                params = {"start": NOW.isoformat(), "end": end.isoformat()}
                self.assert_error(self.client.get(f"{APP_ID}/history", params=params), 422, "invalid_range")

    def test_invalid_history_parameters(self):
        path = f"{APP_ID}/history"
        self.assert_error(self.client.get(path), 422, "validation_error", ["query.start", "query.end"])
        for field, value in (
            ("start", "2025-01-01T04:00:00"), ("end", "2025-01-01T05:00:00+01:00"),
            ("after", "2025-01-01T04:00:00.1234567Z"), ("after", "invalid"),
            ("limit", 0), ("limit", 501), ("limit", "text"),
        ):
            with self.subTest(field=field, value=value):
                response = self.client.get(path, params={**self.window, field: value})
                self.assert_error(response, 422, "validation_error", [f"query.{field}"])

    def test_pages_keep_microseconds_without_repeats_or_gaps(self):
        stamps = [NOW + timedelta(microseconds=i) for i in range(6)]
        self.add_samples(stamps[::-1])
        params = {"limit": 2}
        for offset in range(0, 6, 2):
            page = self.get_history(**params)
            observed = [datetime.fromisoformat(point["observed_at"]) for point in page["items"]]
            self.assertEqual(observed, stamps[offset:offset + 2])
            if offset < 4:
                self.assertEqual(page["next_after"], page["items"][-1]["observed_at"])
                params["after"] = page["next_after"]
            else:
                self.assertIsNone(page["next_after"])

    def test_default_minimum_and_maximum_page_sizes(self):
        stamps = [NOW + timedelta(seconds=i) for i in range(501)]
        self.add_samples(stamps[:500])
        self.add_samples(stamps[500:])
        for params, count in (({}, 200), ({"limit": 1}, 1), ({"limit": 500}, 500)):
            page = self.get_history(**params)
            self.assertEqual(len(page["items"]), count)
            self.assertEqual(datetime.fromisoformat(page["next_after"]), stamps[count - 1])
            last = self.get_history(limit=500, after=page["next_after"])
            self.assertEqual([datetime.fromisoformat(p["observed_at"]) for p in last["items"]], stamps[count:])
            self.assertIsNone(last["next_after"])

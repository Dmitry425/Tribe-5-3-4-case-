import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from backend import seed
from backend.database import get_db
from backend.main import app
from backend.models import (
    Batch, FeedHead, MetricEvent, NetdocHost, NetdocLink, NetdocService,
    Object, Sample, Source,
)
from backend.publish_topology import publish_topology
from backend.security import hash_token
from contracts.v1.models import Error, Topology


ROOT = Path(__file__).resolve().parents[1]
URL = "/api/v1/metrics/batches"
DATABASE_URL = os.getenv("ZUNAMI_WRITE_TEST_DATABASE_URL")
NOW = datetime(2025, 1, 1, 4, 1, tzinfo=timezone.utc)
AGENT_A_TOKEN = "test-agent-a"
AGENT_B_TOKEN = "test-agent-b"
WORKER_TOKEN = "test-worker"
OPERATOR_TOKEN = "test-operator"


def point(
    object_id: str = "vm-a.app",
    observed_at: datetime = NOW,
    cpu_pct: float = 25.0,
) -> dict:
    return {
        "object_id": object_id,
        "observed_at": observed_at.isoformat(),
        "runtime_state": "running",
        "cpu_pct": cpu_pct,
        "memory_used_bytes": 4096,
    }


def package(*samples: dict, source_id: str = "agent-a") -> dict:
    return {"batch_id": str(uuid4()), "source_id": source_id, "samples": list(samples)}


class WriteOpenApiTest(unittest.TestCase):
    def test_backend_implements_all_published_operations(self) -> None:
        path = ROOT / "contracts" / "v1" / "openapi.json"
        published = json.loads(path.read_text(encoding="utf-8"))
        actual = app.openapi()
        self.assertEqual(actual["info"], published["info"])
        self.assertEqual(actual["paths"], published["paths"])
        self.assertEqual(actual["components"], published["components"])

    def test_batch_operation_matches_published_contract(self):
        path = ROOT / "contracts" / "v1" / "openapi.json"
        published = json.loads(path.read_text(encoding="utf-8"))
        actual = app.openapi()
        self.assertEqual(actual["paths"][URL], published["paths"][URL])
        for model in ("Batch", "Receipt", "Sample", "Error", "Issue"):
            self.assertEqual(
                actual["components"]["schemas"][model],
                published["components"]["schemas"][model],
            )
        self.assertEqual(
            actual["components"]["securitySchemes"]["Bearer"],
            published["components"]["securitySchemes"]["Bearer"],
        )


@unittest.skipUnless(
    DATABASE_URL, "Set ZUNAMI_WRITE_TEST_DATABASE_URL for PostgreSQL tests"
)
class PostgresApiTest(unittest.TestCase):
    now = NOW

    def setUp(self) -> None:
        self.schema = f"write_api_{uuid4().hex}"
        admin_engine = create_engine(DATABASE_URL)
        self.addCleanup(admin_engine.dispose)
        with admin_engine.begin() as connection:
            connection.execute(CreateSchema(self.schema))

        def drop_schema() -> None:
            with admin_engine.begin() as connection:
                connection.execute(DropSchema(self.schema, cascade=True))

        self.addCleanup(drop_schema)
        self.engine = create_engine(
            DATABASE_URL,
            connect_args={
                "application_name": self.schema,
                "options": f"-csearch_path={self.schema} -ctimezone=Asia/Vladivostok "
                           "-cstatement_timeout=10000",
            },
        )
        self.addCleanup(self.engine.dispose)
        self.alembic_config = Config(str(ROOT / "alembic.ini"))
        self.alembic_config.set_main_option("script_location", str(ROOT / "migrations"))
        with patch("backend.database.get_engine", return_value=self.engine):
            command.upgrade(self.alembic_config, "head")

        def test_db():
            with Session(self.engine) as db:
                yield db

        self.enterContext(patch.dict(app.dependency_overrides, {get_db: test_db}))
        self.enterContext(patch.dict(os.environ, {
            "DB_PASSWORD": "test-db-password",
            "WORKER_TOKEN": WORKER_TOKEN,
            "OPERATOR_TOKEN": OPERATOR_TOKEN,
        }))
        for module in ("backend.write_api", "backend.read_api"):
            clock = self.enterContext(patch(f"{module}.datetime", wraps=datetime))
            clock.now.return_value = self.now
        self.client = self.enterContext(TestClient(app))

    def post(self, batch: dict, token: str | None = AGENT_A_TOKEN) -> Response:
        headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        return self.client.post(URL, json=batch, headers=headers)

    def assert_receipt(
        self, response: Response, batch: dict, result: str, inserted_samples: int
    ) -> None:
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {
            "batch_id": batch["batch_id"],
            "result": result,
            "inserted_samples": inserted_samples,
        })

    def assert_error(
        self, response: Response, status: int, code: str, fields: tuple[str, ...] = ()
    ) -> None:
        self.assertEqual(response.status_code, status, response.text)
        error = Error.model_validate(response.json())
        self.assertEqual(error.code, code)
        self.assertTrue(error.message)
        self.assertCountEqual([issue.field for issue in error.details], fields)
        expected_challenge = "Bearer" if status == 401 else None
        self.assertEqual(response.headers.get("WWW-Authenticate"), expected_challenge)

    def state(self) -> tuple[int, int, int, int]:
        with Session(self.engine) as db:
            batches = db.scalar(select(func.count()).select_from(Batch))
            samples = db.scalar(select(func.count()).select_from(Sample))
            events = db.scalar(select(func.count()).select_from(MetricEvent))
            head = db.get(FeedHead, 1)
            return batches, samples, events, head.last_sequence

    def events(self) -> list:
        with Session(self.engine) as db:
            query = select(
                MetricEvent.sequence, MetricEvent.source_id,
                MetricEvent.object_id, MetricEvent.observed_at,
            ).order_by(MetricEvent.sequence)
            return db.execute(query).all()

    def wait_for_blocked(self, pattern: str, count: int = 1) -> None:
        query = text("""
            SELECT count(*) FROM pg_stat_activity
            WHERE application_name = :name
              AND wait_event_type = 'Lock'
              AND query LIKE :pattern
        """)
        deadline = monotonic() + 5
        with self.engine.connect() as db:
            db.execution_options(isolation_level="AUTOCOMMIT")
            while monotonic() < deadline:
                blocked = db.scalar(query, {"name": self.schema, "pattern": pattern})
                if blocked == count:
                    return
                sleep(0.02)
        self.fail(f"Expected {count} PostgreSQL lock waiters for {pattern}")

    def register(
        self,
        object_id: str = "vm-a.new",
        name: str = "Новый контейнер",
        token: str | None = AGENT_A_TOKEN,
        source_id: str = "agent-a",
    ) -> Response:
        path = f"/api/v1/sources/{source_id}/containers/{object_id}"
        headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        return self.client.put(path, headers=headers, json={"name": name})


class PublishTopologyTest(PostgresApiTest):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(patch("backend.database.get_engine", return_value=self.engine))
        with Session(self.engine) as db, db.begin():
            seed.ensure_objects(db)
            db.add(Object(
                id="vm-a.web-check", name="Web", kind="container", parent_id="vm-a"
            ))
            db.add(Object(
                id="vm-b.echo", name="Echo", kind="container", parent_id="vm-b"
            ))

    def publish(self, *, update: bool = False) -> None:
        publish_topology(
            vm_a_ip=IPv4Address("192.0.2.10"),
            vm_b_ip=IPv4Address("192.0.2.20"),
            web_check_criticality="low",
            echo_criticality="critical",
            update=update,
        )

    def export(self) -> Topology:
        response = self.client.get("/api/v1/integrations/netdoc/topology")
        self.assertEqual(response.status_code, 200, response.text)
        return Topology.model_validate(response.json())

    def test_repeat_publishes_one_link_and_uses_catalog_names(self) -> None:
        self.publish()
        self.publish()
        topology = self.export()
        self.assertEqual(
            [(host.id, str(host.ip)) for host in topology.hosts],
            [("vm-a", "192.0.2.10"), ("vm-b", "192.0.2.20")],
        )
        self.assertEqual(
            [(s.id, s.name, s.host_id, s.criticality) for s in topology.services],
            [("vm-a.web-check", "Web", "vm-a", "low"),
             ("vm-b.echo", "Echo", "vm-b", "critical")],
        )
        self.assertEqual(topology.model_dump()["links"], [{
            "from_service_id": "vm-a.web-check",
            "to_service_id": "vm-b.echo",
            "protocol": "tcp",
            "port": 8082,
        }])

    def test_missing_container_is_not_created(self) -> None:
        with Session(self.engine) as db, db.begin():
            db.delete(db.get(Object, "vm-b.echo"))
        with self.assertRaisesRegex(ValueError, "vm-b.echo"):
            self.publish()
        with Session(self.engine) as db:
            self.assertIsNone(db.get(Object, "vm-b.echo"))
        self.assertEqual(self.export().hosts, [])

    def test_wrong_parent_or_kind_prevents_publication(self) -> None:
        with Session(self.engine) as db, db.begin():
            db.get(Object, "vm-b.echo").parent_id = "vm-a"
        with self.assertRaisesRegex(ValueError, "vm-b.echo"):
            self.publish()
        with Session(self.engine) as db, db.begin():
            db.get(Object, "vm-b.echo").parent_id = "vm-b"
            db.get(Object, "vm-b").kind = "server"
        with self.assertRaisesRegex(ValueError, "vm-b"):
            self.publish()
        self.assertEqual(self.export().hosts, [])

    def test_conflict_on_last_service_rolls_back_earlier_inserts(self) -> None:
        with Session(self.engine) as db, db.begin():
            db.add(NetdocHost(vm_id="vm-b", ip=IPv4Address("192.0.2.20")))
            db.flush()
            db.add(NetdocService(
                container_id="vm-b.echo", host_id="vm-b", criticality="high"
            ))
        before = self.export()
        with self.assertRaisesRegex(ValueError, "vm-b.echo"):
            self.publish()
        self.assertEqual(self.export(), before)

    def test_explicit_update_preserves_unrelated_data(self) -> None:
        self.publish()
        with Session(self.engine) as db, db.begin():
            db.get(NetdocHost, "vm-a").ip = IPv4Address("192.0.2.11")
            db.get(NetdocService, "vm-b.echo").criticality = "high"
            db.add(NetdocHost(vm_id="vm-sim", ip=IPv4Address("192.0.2.30")))
            db.add(NetdocLink(
                from_service_id="vm-b.echo", to_service_id="vm-a.web-check",
                protocol="udp", port=53,
            ))
        before = self.export()
        with self.assertRaisesRegex(ValueError, "vm-a"):
            self.publish()
        self.assertEqual(self.export(), before)
        self.publish(update=True)
        after = self.export()
        self.assertEqual(str(after.hosts[0].ip), "192.0.2.10")
        self.assertEqual(after.services[1].criticality, "critical")
        self.assertEqual(after.hosts[2], before.hosts[2])
        self.assertEqual(after.links, before.links)


class WriteApiTest(PostgresApiTest):
    def setUp(self) -> None:
        super().setUp()
        with Session(self.engine) as db, db.begin():
            for object_id, kind, parent_id in (
                ("dc", "datacenter", None),
                ("rack", "rack", "dc"),
                ("server", "server", "rack"),
                ("vm-a", "vm", "server"),
                ("vm-b", "vm", "server"),
                ("vm-a.app", "container", "vm-a"),
                ("independent", "container", "vm-a"),
                ("vm-a.foreign", "container", "vm-b"),
            ):
                db.add(Object(
                    id=object_id, name=object_id, kind=kind, parent_id=parent_id
                ))
                db.flush()
            db.add_all([
                Source(id="agent-a", vm_id="vm-a", interval_seconds=10,
                       credential_hash=hash_token(AGENT_A_TOKEN)),
                Source(id="agent-b", vm_id="vm-b", interval_seconds=10,
                       credential_hash=hash_token(AGENT_B_TOKEN)),
            ])

    def test_readiness_uses_migrated_cursor_and_live_postgresql(self) -> None:
        self.assertEqual(self.state(), (0, 0, 0, 0))
        ready = self.client.get("/readyz")
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json(), {"status": "ok"})

        with self.engine.begin() as db:
            db.execute(delete(FeedHead))
        not_ready = self.client.get("/readyz")
        self.assertEqual(not_ready.status_code, 503)
        self.assertEqual(not_ready.json()["reason"], "feed_head_missing")
        self.assertEqual(self.client.get("/healthz").status_code, 200)

    def test_readiness_rejects_service_token_matching_stored_agent(self) -> None:
        with patch.dict(os.environ, {"WORKER_TOKEN": AGENT_A_TOKEN}):
            not_ready = self.client.get("/readyz")
            self.assert_error(self.post(package(point())), 401, "unauthorized")
        self.assertEqual(not_ready.status_code, 503)
        self.assertEqual(not_ready.json()["reason"], "service_token_conflict")
        self.assertEqual(self.client.get("/readyz").status_code, 200)

    def test_upgrade_preserves_existing_events_and_cursor(self) -> None:
        with patch("backend.database.get_engine", return_value=self.engine):
            command.downgrade(self.alembic_config, "c4f7a16d0b32")
            batch = package(point())
            self.assert_receipt(self.post(batch), batch, "accepted", 1)
            existing_events = self.events()
            with Session(self.engine) as db, db.begin():
                db.get(FeedHead, 1).last_sequence = 42
            command.upgrade(self.alembic_config, "head")

        self.assertEqual(self.events(), existing_events)
        self.assertEqual(self.state(), (1, 1, 1, 42))
        self.assert_receipt(self.post(batch), batch, "duplicate", 0)
        next_batch = package(point("vm-a"))
        self.assert_receipt(self.post(next_batch), next_batch, "accepted", 1)
        self.assertEqual([event.sequence for event in self.events()], [1, 43])

    def test_upgrade_recovers_missing_or_behind_cursor_from_existing_events(self) -> None:
        batch = package(point(), point("vm-a"))
        self.assert_receipt(self.post(batch), batch, "accepted", 2)
        existing_events = self.events()
        with patch("backend.database.get_engine", return_value=self.engine):
            for missing, reason in ((True, "feed_head_missing"), (False, "feed_head_behind")):
                with self.subTest(reason=reason):
                    command.downgrade(self.alembic_config, "c4f7a16d0b32")
                    with Session(self.engine) as db, db.begin():
                        head = db.get(FeedHead, 1)
                        if missing:
                            db.delete(head)
                        else:
                            head.last_sequence = 1
                    not_ready = self.client.get("/readyz")
                    self.assertEqual(not_ready.status_code, 503)
                    self.assertEqual(not_ready.json()["reason"], reason)
                    command.upgrade(self.alembic_config, "head")
                    self.assertEqual(self.state(), (1, 2, 2, 2))
                    self.assertEqual(self.events(), existing_events)
                    self.assertEqual(self.client.get("/readyz").status_code, 200)
        next_batch = package(point("independent"))
        self.assert_receipt(self.post(next_batch), next_batch, "accepted", 1)
        self.assertEqual([event.sequence for event in self.events()], [1, 2, 3])

    def test_register_container_catalog_and_ingest(self) -> None:
        object_id = "vm-a.new"
        response = self.register(object_id)
        self.assertEqual(response.status_code, 200, response.text)
        expected = {
            "id": object_id, "parent_id": "vm-a", "kind": "container",
            "source_id": "agent-a", "name": "Новый контейнер",
        }
        self.assertEqual(response.json(), expected)
        self.assertEqual(self.register(object_id).json(), expected)
        expected["name"] = "Другое имя"
        self.assertEqual(self.register(object_id, expected["name"]).json(), expected)
        inventory = self.client.get("/api/v1/objects")
        self.assertEqual(inventory.status_code, 200, inventory.text)
        self.assertIn(expected, inventory.json()["items"])

        batch = package(point(object_id, cpu_pct=85))
        self.assert_receipt(self.post(batch), batch, "accepted", 1)
        latest = self.client.get(f"/api/v1/objects/{object_id}/latest")
        self.assertEqual(latest.status_code, 200, latest.text)
        self.assertEqual(latest.json()["status"], "high_cpu")
        history = self.client.get(f"/api/v1/objects/{object_id}/history", params={
            "start": NOW.isoformat(),
            "end": (NOW + timedelta(seconds=1)).isoformat(),
        })
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()["items"], [latest.json()["sample"]])

    def test_registration_access_validation_and_conflicts(self) -> None:
        for token in (None, "wrong", "invalid token"):
            self.assert_error(self.register(token=token), 401, "unauthorized")
        for token in (AGENT_B_TOKEN, OPERATOR_TOKEN, WORKER_TOKEN):
            self.assert_error(self.register(token=token), 403, "forbidden")
        self.assert_error(self.register(source_id="absent"), 403, "forbidden")
        for object_id in ("vm-a", "vm-a.", "vm-b.echo"):
            self.assert_error(self.register(object_id), 422, "invalid_container_id")
        self.assert_error(
            self.register("vm-a.Upper"), 422, "validation_error", ("path.object_id",)
        )
        for name in ("", " ", "X" * 121, "Ноль\x00"):
            self.assert_error(
                self.register(name=name), 422, "validation_error", ("body.name",)
            )
        self.assert_error(self.register("vm-a.foreign"), 403, "object_forbidden")

        with Session(self.engine) as db, db.begin():
            db.add(Object(id="vm-a.server", name="Сервер", kind="server", parent_id="rack"))
        self.assert_error(self.register("vm-a.server"), 403, "object_forbidden")
        with Session(self.engine) as db, db.begin():
            foreign = db.get(Object, "vm-a.foreign")
            self.assertEqual((foreign.parent_id, foreign.name), ("vm-b", "vm-a.foreign"))
            server = db.get(Object, "vm-a.server")
            self.assertEqual((server.kind, server.name), ("server", "Сервер"))
            self.assertIsNone(db.get(Object, "vm-a.new"))
            db.get(Source, "agent-a").vm_id = "server"
        self.assert_error(self.register(), 422, "validation_error")

    def test_concurrent_registration_retries(self) -> None:
        object_id = "vm-a.concurrent"
        with ThreadPoolExecutor(max_workers=4) as executor:
            responses = list(executor.map(lambda _: self.register(object_id), range(8)))
        for response in responses:
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), responses[0].json())
        with Session(self.engine) as db:
            row = db.get(Object, object_id)
            self.assertEqual((row.parent_id, row.kind, row.name), (
                "vm-a", "container", "Новый контейнер",
            ))

    def test_concurrent_registration_cannot_move_a_container(self) -> None:
        other_vm = "vm-a.group"
        object_id = f"{other_vm}.app"
        with Session(self.engine) as db, db.begin():
            db.add(Object(id=other_vm, name=other_vm, kind="vm", parent_id="server"))
            db.flush()
            db.get(Source, "agent-b").vm_id = other_vm

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(self.register, object_id, "Первое имя")
            second = executor.submit(
                self.register, object_id, "Второе имя", AGENT_B_TOKEN, "agent-b"
            )
            first_response = first.result(timeout=10)
            second_response = second.result(timeout=10)
        if first_response.status_code == 200:
            winner, conflict = first_response, second_response
        else:
            winner, conflict = second_response, first_response

        self.assertEqual(winner.status_code, 200, winner.text)
        self.assert_error(conflict, 403, "object_forbidden")
        saved = winner.json()
        with Session(self.engine) as db:
            row = db.get(Object, object_id)
            self.assertEqual((row.parent_id, row.name), (saved["parent_id"], saved["name"]))

    def test_registration_source_disappears_after_authentication(self) -> None:
        with ThreadPoolExecutor(max_workers=1) as executor:
            with self.engine.begin() as db:
                db.execute(delete(Source).where(Source.id == "agent-a"))
                pending = executor.submit(self.register)
                self.wait_for_blocked("%JOIN sources%FOR SHARE%")
            self.assert_error(pending.result(timeout=10), 404, "source_unknown")

    def test_settings_access_and_validation(self) -> None:
        path = "/api/v1/sources/agent-a/settings"
        unknown_path = "/api/v1/sources/absent/settings"
        body = {"interval_seconds": 60}
        admin = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
        for token in (None, "wrong"):
            headers = {} if token is None else {"Authorization": f"Bearer {token}"}
            self.assert_error(self.client.get(path, headers=headers), 401, "unauthorized")
            self.assert_error(
                self.client.put(path, headers=headers, json=body), 401, "unauthorized"
            )
        for token in (AGENT_A_TOKEN, AGENT_B_TOKEN, WORKER_TOKEN):
            headers = {"Authorization": f"Bearer {token}"}
            if token != AGENT_A_TOKEN:
                self.assert_error(self.client.get(path, headers=headers), 403, "forbidden")
            self.assert_error(
                self.client.put(path, headers=headers, json=body), 403, "forbidden"
            )
        agent = {"Authorization": f"Bearer {AGENT_A_TOKEN}"}
        self.assert_error(self.client.get(unknown_path, headers=agent), 403, "forbidden")
        self.assert_error(self.client.get(unknown_path, headers=admin), 404, "source_unknown")
        self.assert_error(
            self.client.put(unknown_path, headers=admin, json=body), 404, "source_unknown"
        )
        self.assert_error(
            self.client.get("/api/v1/sources/Bad/settings", headers=admin),
            422, "validation_error", ("path.source_id",),
        )
        for invalid in (False, "60", 60.0, 9, 3601, None):
            with self.subTest(interval=invalid):
                response = self.client.put(
                    path, headers=admin, json={"interval_seconds": invalid}
                )
                self.assert_error(
                    response, 422, "validation_error", ("body.interval_seconds",)
                )
        self.assert_error(
            self.client.put(path, headers=admin, json={}),
            422, "validation_error", ("body.interval_seconds",),
        )
        self.assertEqual(self.client.get(path, headers=admin).json()["interval_seconds"], 10)

    def test_settings_persist_and_change_latest_freshness(self) -> None:
        sample = point(observed_at=NOW - timedelta(seconds=30), cpu_pct=90)
        batch = package(sample)
        self.assert_receipt(self.post(batch), batch, "accepted", 1)
        latest_path = "/api/v1/objects/vm-a.app/latest"
        stale = self.client.get(latest_path).json()
        self.assertEqual((stale["interval_seconds"], stale["status"]), (10, "no_data"))

        path = "/api/v1/sources/agent-a/settings"
        admin = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
        agent = {"Authorization": f"Bearer {AGENT_A_TOKEN}"}
        other = {"Authorization": f"Bearer {AGENT_B_TOKEN}"}
        for interval, status in ((3600, "high_cpu"), (10, "no_data")):
            expected = {"source_id": "agent-a", "interval_seconds": interval}
            response = self.client.put(path, headers=admin, json={"interval_seconds": interval})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), expected)
            self.assertEqual(self.client.get(path, headers=agent).json(), expected)
            self.assertEqual(self.client.get(path, headers=admin).json(), expected)
            with Session(self.engine) as db:
                self.assertEqual(db.get(Source, "agent-a").interval_seconds, interval)
            latest = self.client.get(latest_path).json()
            self.assertEqual((latest["interval_seconds"], latest["status"]), (interval, status))
            self.assertEqual(latest["sample"], stale["sample"])
        other_path = "/api/v1/sources/agent-b/settings"
        self.assertEqual(self.client.get(other_path, headers=other).json()["interval_seconds"], 10)

    def test_feed_access_and_cursor_validation(self) -> None:
        path = "/api/v1/events"
        worker = {"Authorization": f"Bearer {WORKER_TOKEN}"}
        for token in (None, "wrong"):
            headers = {} if token is None else {"Authorization": f"Bearer {token}"}
            self.assert_error(self.client.get(path, headers=headers), 401, "unauthorized")
        for token in (AGENT_A_TOKEN, AGENT_B_TOKEN, OPERATOR_TOKEN):
            headers = {"Authorization": f"Bearer {token}"}
            self.assert_error(self.client.get(path, headers=headers), 403, "forbidden")
        for params, field in (
            ({"after": -1}, "query.after"),
            ({"after": "unknown"}, "query.after"),
            ({"after": "1.5"}, "query.after"),
            ({"limit": 0}, "query.limit"),
            ({"limit": 501}, "query.limit"),
        ):
            self.assert_error(
                self.client.get(path, headers=worker, params=params),
                422, "validation_error", (field,),
            )
        for after in (1, 2**63):
            self.assert_error(
                self.client.get(path, headers=worker, params={"after": after}),
                409, "cursor_ahead",
            )
        for seeded in (True, False):
            with self.subTest(seeded=seeded):
                if not seeded:
                    with self.engine.begin() as db:
                        db.execute(delete(FeedHead))
                response = self.client.get(path, headers=worker)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), {"items": [], "next_cursor": 0})

    def test_feed_pages_resume_and_include_late_samples_in_commit_order(self) -> None:
        first = package(point("vm-a.app", cpu_pct=85), point("vm-a"))
        self.assert_receipt(self.post(first), first, "accepted", 2)
        worker = {"Authorization": f"Bearer {WORKER_TOKEN}"}
        path = "/api/v1/events"
        response = self.client.get(path, headers=worker, params={"limit": 1})
        self.assertEqual(response.status_code, 200, response.text)
        page = response.json()
        self.assertEqual(page["next_cursor"], 1)
        items = page["items"]

        late_time = NOW - timedelta(seconds=3)
        late = package(point(observed_at=late_time, cpu_pct=0))
        other = package(point("vm-b"), source_id="agent-b")
        self.assert_receipt(self.post(late), late, "accepted", 1)
        self.assert_receipt(self.post(other, AGENT_B_TOKEN), other, "accepted", 1)
        self.assert_receipt(self.post(first), first, "duplicate", 0)

        for cursor, expected_next in ((1, 3), (3, 4), (4, 4)):
            response = self.client.get(
                path, headers=worker, params={"after": cursor, "limit": 2}
            )
            self.assertEqual(response.status_code, 200, response.text)
            page = response.json()
            self.assertEqual(page["next_cursor"], expected_next)
            items.extend(page["items"])
        self.assertEqual([event["sequence"] for event in items], [1, 2, 3, 4])
        self.assertEqual([event["source_id"] for event in items], [
            "agent-a", "agent-a", "agent-a", "agent-b",
        ])
        self.assertEqual([event["sample"]["object_id"] for event in items], [
            "vm-a.app", "vm-a", "vm-a.app", "vm-b",
        ])
        self.assertEqual(items[2]["sample"]["observed_at"], "2025-01-01T04:00:57Z")
        self.assertEqual(items[2]["sample"]["cpu_pct"], 0)
        self.assertEqual(page, {"items": [], "next_cursor": 4})

    def test_feed_only_reads_committed_events(self) -> None:
        first = package(point("vm-a"))
        self.assert_receipt(self.post(first), first, "accepted", 1)
        second = package(point("vm-a.app"))
        worker = {"Authorization": f"Bearer {WORKER_TOKEN}"}
        path = "/api/v1/events?after=1"

        with ThreadPoolExecutor(max_workers=1) as executor:
            with Session(self.engine) as db, db.begin():
                db.get(FeedHead, 1, with_for_update=True)
                pending = executor.submit(self.post, second)
                self.wait_for_blocked("%FROM feed_head%FOR UPDATE%")
                response = self.client.get(path, headers=worker)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), {"items": [], "next_cursor": 1})
            self.assert_receipt(pending.result(timeout=10), second, "accepted", 1)

        response = self.client.get(path, headers=worker)
        self.assertEqual(response.status_code, 200, response.text)
        page = response.json()
        self.assertEqual(page["next_cursor"], 2)
        self.assertEqual([event["sequence"] for event in page["items"]], [2])

    def test_topology_is_public_without_publications(self) -> None:
        path = "/api/v1/integrations/netdoc/topology"
        expected = {"schema_version": "1.0", "hosts": [], "services": [], "links": []}
        for token in (None, "wrong", AGENT_A_TOKEN, WORKER_TOKEN, OPERATOR_TOKEN):
            headers = {} if token is None else {"Authorization": f"Bearer {token}"}
            response = self.client.get(path, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), expected)

    def test_topology_matches_v1_example_and_reflects_catalog_updates(self) -> None:
        path = "/api/v1/integrations/netdoc/topology"
        example_path = ROOT / "contracts" / "v1" / "examples" / "topology.json"
        example = json.loads(example_path.read_text(encoding="utf-8"))
        topology = Topology.model_validate(example)
        with Session(self.engine) as db, db.begin():
            for object_id, kind, parent_id in (
                ("dc-b", "datacenter", None),
                ("rack-b", "rack", "dc-b"),
                ("server-b", "server", "rack-b"),
                ("vm-b.echo", "container", "vm-b"),
                ("vm-c", "vm", "server-b"),
                ("vm-c.app", "container", "vm-c"),
            ):
                db.add(Object(id=object_id, kind=kind, parent_id=parent_id, name=object_id))
                db.flush()
            db.get(Object, "vm-b").parent_id = "server-b"
            db.add(Object(
                id="vm-a.web-check", kind="container", parent_id="vm-a",
                name="Проверка HTTP",
            ))
            db.flush()
            for host in topology.hosts:
                db.get(Object, host.id).name = host.name
                db.add(NetdocHost(vm_id=host.id, ip=host.ip))
            db.flush()
            for service in topology.services:
                db.get(Object, service.id).name = service.name
                db.add(NetdocService(
                    container_id=service.id, host_id=service.host_id,
                    criticality=service.criticality,
                ))
            db.flush()
            for link in topology.links:
                db.add(NetdocLink(**link.model_dump()))

        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), example)

        unpublished = self.register("vm-a.unpublished")
        self.assertEqual(unpublished.status_code, 200, unpublished.text)
        renamed = self.register("vm-b.echo", "Новое имя", AGENT_B_TOKEN, "agent-b")
        self.assertEqual(renamed.status_code, 200, renamed.text)
        with Session(self.engine) as db, db.begin():
            db.get(NetdocHost, "vm-b").ip = IPv4Address("192.0.2.12")
            db.add(NetdocHost(vm_id="vm-c", ip=IPv4Address("192.0.2.13")))
            db.flush()
            db.add(NetdocService(container_id="vm-c.app", host_id="vm-c", criticality="low"))
            db.flush()
            db.add(NetdocLink(
                from_service_id="vm-c.app", to_service_id="vm-b.echo",
                protocol="udp", port=53,
            ))

        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        actual = Topology.model_validate(response.json())
        self.assertEqual([host.id for host in actual.hosts], ["vm-a", "vm-b", "vm-c"])
        self.assertEqual(actual.hosts[1].ip, IPv4Address("192.0.2.12"))
        self.assertEqual([service.id for service in actual.services], [
            "vm-a.web-check", "vm-b.echo", "vm-c.app",
        ])
        self.assertEqual(actual.services[1].name, "Новое имя")
        self.assertEqual([link.model_dump() for link in actual.links], [
            example["links"][0],
            {"from_service_id": "vm-c.app", "to_service_id": "vm-b.echo",
             "protocol": "udp", "port": 53},
        ])
        inventory = self.client.get("/api/v1/objects")
        self.assertEqual(inventory.status_code, 200, inventory.text)
        parents = {item["id"]: item["parent_id"] for item in inventory.json()["items"]}
        self.assertEqual(parents["vm-a.unpublished"], "vm-a")
        self.assertEqual(parents["vm-a"], "server")
        self.assertEqual(parents["vm-b"], "server-b")
        self.assertEqual(parents["vm-c"], "server-b")
        self.assertEqual(parents["server"], "rack")
        self.assertEqual(parents["server-b"], "rack-b")
        self.assertEqual(parents["rack"], "dc")
        self.assertEqual(parents["rack-b"], "dc-b")
        for service in actual.services:
            self.assertEqual(parents[service.id], service.host_id)

    def test_topology_excludes_inconsistent_publications_and_links(self) -> None:
        with Session(self.engine) as db, db.begin():
            db.add_all([
                NetdocHost(vm_id="vm-a", ip=IPv4Address("192.0.2.10")),
                NetdocHost(vm_id="vm-b", ip=IPv4Address("192.0.2.11")),
                NetdocHost(vm_id="server", ip=IPv4Address("192.0.2.12")),
            ])
            db.flush()
            db.add_all([
                NetdocService(container_id="vm-a.app", host_id="vm-a", criticality="medium"),
                NetdocService(container_id="vm-a.foreign", host_id="vm-a", criticality="high"),
                NetdocService(container_id="vm-b", host_id="server", criticality="high"),
            ])
            db.flush()
            db.add(NetdocLink(
                from_service_id="vm-a.app", to_service_id="vm-a.foreign",
                protocol="tcp", port=8082,
            ))
        with self.assertRaises(IntegrityError), Session(self.engine) as db, db.begin():
            db.add(NetdocLink(
                from_service_id="vm-a.app", to_service_id="absent",
                protocol="tcp", port=8082,
            ))

        response = self.client.get("/api/v1/integrations/netdoc/topology")
        self.assertEqual(response.status_code, 200, response.text)
        topology = Topology.model_validate(response.json())
        self.assertEqual([host.id for host in topology.hosts], ["vm-a", "vm-b"])
        self.assertEqual([service.id for service in topology.services], ["vm-a.app"])
        self.assertEqual(topology.links, [])

    def test_write_events_and_read_late_samples(self):
        newest = package(
            point("vm-a.app", cpu_pct=85), point("vm-a"), point("independent")
        )
        self.assert_receipt(self.post(newest), newest, "accepted", 3)
        late_time = NOW - timedelta(seconds=3)
        late = package(point(observed_at=late_time, cpu_pct=0))
        self.assert_receipt(self.post(late), late, "accepted", 1)

        self.assertEqual(self.state(), (2, 4, 4, 4))
        self.assertEqual(self.events(), [
            (1, "agent-a", "vm-a.app", NOW),
            (2, "agent-a", "vm-a", NOW),
            (3, "agent-a", "independent", NOW),
            (4, "agent-a", "vm-a.app", late_time),
        ])
        with Session(self.engine) as db:
            batch_id = UUID(newest["batch_id"])
            stored = db.get(Batch, ("agent-a", batch_id))
            self.assertEqual(stored.sample_count, 3)
            self.assertRegex(stored.payload_hash, r"^[0-9a-f]{64}$")
            sample = db.get(Sample, ("vm-a.app", NOW))
            self.assertEqual(sample.batch_id, batch_id)
            self.assertEqual(sample.source_id, "agent-a")

        path = "/api/v1/objects/vm-a.app"
        latest = self.client.get(f"{path}/latest")
        history = self.client.get(f"{path}/history", params={
            "start": late_time.isoformat(),
            "end": (NOW + timedelta(seconds=1)).isoformat(),
        })
        self.assertEqual(latest.status_code, 200, latest.text)
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(latest.json()["status"], "high_cpu")
        self.assertEqual(latest.json()["sample"]["observed_at"], "2025-01-01T04:01:00Z")
        items = history.json()["items"]
        self.assertEqual([sample["cpu_pct"] for sample in items], [0, 85])
        self.assertEqual(items[-1], latest.json()["sample"])

    def test_repeat_normalized_payload_and_reject_changes(self):
        original = package(point(cpu_pct=0), point("vm-a"))
        self.assert_receipt(self.post(original), original, "accepted", 2)

        first = dict(reversed(list(original["samples"][0].items())))
        first.update(observed_at="2025-01-01T04:01:00.000000Z", cpu_pct=-0.0)
        retry = {
            "samples": [first, original["samples"][1]],
            "source_id": original["source_id"],
            "batch_id": original["batch_id"].upper(),
        }
        self.assert_receipt(self.post(retry), original, "duplicate", 0)
        changed = {
            **original,
            "samples": [{**first, "cpu_pct": 1}, original["samples"][1]],
        }
        self.assert_error(self.post(changed), 409, "batch_conflict")
        reversed_batch = {**original, "samples": original["samples"][::-1]}
        self.assert_error(self.post(reversed_batch), 409, "batch_conflict")
        self.assertEqual(self.state(), (1, 2, 2, 2))
        self.assertEqual(self.events(), [
            (1, "agent-a", "vm-a.app", NOW),
            (2, "agent-a", "vm-a", NOW),
        ])

    def test_batch_id_is_scoped_to_source(self):
        first = package(point())
        second = package(point("vm-b"), source_id="agent-b")
        second["batch_id"] = first["batch_id"]
        self.assert_receipt(self.post(first), first, "accepted", 1)
        self.assert_receipt(self.post(second, AGENT_B_TOKEN), second, "accepted", 1)
        self.assertEqual(self.state(), (2, 2, 2, 2))

    def test_authentication_and_source_permissions(self):
        batch = package(point())
        for token in (None, "wrong", "invalid token"):
            with self.subTest(token=token):
                self.assert_error(self.post(batch, token), 401, "unauthorized")
        for token in (WORKER_TOKEN, OPERATOR_TOKEN, AGENT_B_TOKEN):
            with self.subTest(token=token):
                self.assert_error(self.post(batch, token), 403, "forbidden")
        self.assert_error(
            self.post({**batch, "source_id": "unregistered"}), 403, "forbidden"
        )
        self.assertEqual(self.state(), (0, 0, 0, 0))

    def test_rotation_during_registration_and_ingest_rejects_old_token(self) -> None:
        batch = package(point())
        with ThreadPoolExecutor(max_workers=2) as executor:
            with Session(self.engine) as db, db.begin():
                db.get(Source, "agent-a").credential_hash = hash_token("rotated")
                db.flush()
                registering = executor.submit(self.register)
                writing = executor.submit(self.post, batch)
                self.wait_for_blocked("%sources%FOR SHARE%", count=2)
            for future in (registering, writing):
                self.assert_error(future.result(timeout=10), 401, "unauthorized")
        self.assertEqual(self.state(), (0, 0, 0, 0))
        with Session(self.engine) as db:
            self.assertIsNone(db.get(Object, "vm-a.new"))
        self.assert_receipt(self.post(batch, "rotated"), batch, "accepted", 1)

    def test_source_disappears_after_authentication(self):
        batch = package(point("vm-b"), source_id="agent-b")
        with ThreadPoolExecutor(max_workers=1) as executor:
            with self.engine.begin() as db:
                db.execute(delete(Source).where(Source.id == "agent-b"))
                pending = executor.submit(self.post, batch, AGENT_B_TOKEN)
                self.wait_for_blocked("%FROM sources%FOR SHARE%")

            self.assert_error(pending.result(timeout=10), 404, "source_unknown")
        self.assertEqual(self.state(), (0, 0, 0, 0))

    def test_invalid_objects_rollback_entire_package(self):
        cases = (
            ("vm-b", 403, "object_forbidden"),
            ("vm-a.foreign", 403, "object_forbidden"),
            ("vm-a.unknown", 404, "object_unknown"),
            ("server", 422, "not_measurable"),
        )
        for object_id, status, code in cases:
            with self.subTest(object_id=object_id):
                batch = package(point(), point(object_id))
                self.assert_error(self.post(batch), status, code)
                self.assertEqual(self.state(), (0, 0, 0, 0))

    def test_invalid_fields_and_size(self):
        cases = (
            ("cpu_pct", 101, "body.samples.0.cpu_pct"),
            ("cpu_pct", "25", "body.samples.0.cpu_pct"),
            ("memory_used_bytes", -1, "body.samples.0.memory_used_bytes"),
            ("memory_used_bytes", 2**63, "body.samples.0.memory_used_bytes"),
            ("observed_at", "2025-01-01T04:01:00+01:00", "body.samples.0.observed_at"),
            ("runtime_state", "stopped", "body.samples.0"),
        )
        for field, value, path in cases:
            with self.subTest(field=field, value=value):
                sample = {**point(), field: value}
                self.assert_error(
                    self.post(package(sample)), 422, "validation_error", (path,)
                )
        for samples in ([], [point()] * 501):
            self.assert_error(
                self.post(package(*samples)), 422, "validation_error", ("body.samples",)
            )
        self.assertEqual(self.state(), (0, 0, 0, 0))

    def test_time_and_bigint_boundaries_and_stopped_sample(self):
        limit = NOW + timedelta(seconds=60)
        too_late = point(observed_at=limit + timedelta(microseconds=1))
        self.assert_error(self.post(package(too_late)), 422, "clock_ahead")

        largest = {**point(observed_at=limit), "memory_used_bytes": 2**63 - 1}
        stopped = {**point("vm-a"), "runtime_state": "stopped",
                   "cpu_pct": None, "memory_used_bytes": None}
        batch = package(largest, stopped)
        self.assert_receipt(self.post(batch), batch, "accepted", 2)
        self.assertEqual(self.state(), (1, 2, 2, 2))

    def test_maximum_package_size(self):
        samples = []
        for offset in range(500):
            samples.append(point(observed_at=NOW - timedelta(microseconds=offset)))
        batch = package(*samples)
        self.assert_receipt(self.post(batch), batch, "accepted", 500)
        self.assertEqual(self.state(), (1, 500, 500, 500))

    def test_sample_conflict_inside_package_and_against_stored_data(self):
        self.assert_error(
            self.post(package(point(), point(cpu_pct=30))), 409, "sample_conflict"
        )
        self.assertEqual(self.state(), (0, 0, 0, 0))

        existing = package(point())
        self.assert_receipt(self.post(existing), existing, "accepted", 1)
        conflicting = package(point("independent"), point(cpu_pct=99))
        self.assert_error(self.post(conflicting), 409, "sample_conflict")
        self.assertEqual(self.state(), (1, 1, 1, 1))

        corrected = {**conflicting, "samples": [conflicting["samples"][0]]}
        self.assert_receipt(self.post(corrected), corrected, "accepted", 1)
        self.assertEqual(self.events(), [
            (1, "agent-a", "vm-a.app", NOW),
            (2, "agent-a", "independent", NOW),
        ])

    def test_postgresql_enforces_sample_check_and_event_foreign_key(self):
        batch = package(point())
        self.assert_receipt(self.post(batch), batch, "accepted", 1)
        cases = (
            ("UPDATE samples SET cpu_pct = 101", "23514"),
            ("UPDATE metric_events SET object_id = 'missing'", "23503"),
        )
        for statement, sqlstate in cases:
            with self.subTest(sqlstate=sqlstate):
                with self.assertRaises(IntegrityError) as raised:
                    with self.engine.begin() as connection:
                        connection.execute(text(statement))
                self.assertEqual(raised.exception.orig.sqlstate, sqlstate)
        self.assertEqual(self.state(), (1, 1, 1, 1))

    def test_commit_failure_rolls_back_batch_samples_events_and_head(self):
        with self.engine.begin() as db:
            db.exec_driver_sql(
                "CREATE TABLE allowed_event_sequences (sequence bigint PRIMARY KEY)"
            )
            db.exec_driver_sql("INSERT INTO allowed_event_sequences VALUES (1)")
            db.exec_driver_sql("""
                ALTER TABLE metric_events ADD CONSTRAINT allowed_sequence
                FOREIGN KEY (sequence) REFERENCES allowed_event_sequences (sequence)
                DEFERRABLE INITIALLY DEFERRED
            """)

        batch = package(point(), point("vm-a"))
        headers = {"Authorization": f"Bearer {AGENT_A_TOKEN}"}
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(URL, json=batch, headers=headers)
        self.assert_error(response, 500, "internal_error")
        self.assertNotIn("allowed_sequence", response.text)
        self.assertNotIn(self.schema, response.text)
        self.assertEqual(self.state(), (0, 0, 0, 0))

        with self.engine.begin() as db:
            db.exec_driver_sql("INSERT INTO allowed_event_sequences VALUES (2)")
        self.assert_receipt(self.post(batch), batch, "accepted", 2)
        self.assertEqual(self.events(), [
            (1, "agent-a", "vm-a.app", NOW),
            (2, "agent-a", "vm-a", NOW),
        ])

    def test_concurrent_retries_wait_for_first_transaction(self):
        batch = package(point(), point("vm-a"))
        changed = {**batch, "samples": [point(cpu_pct=50)]}
        with ThreadPoolExecutor(max_workers=3) as executor:
            with Session(self.engine) as db, db.begin():
                db.execute(select(FeedHead).where(FeedHead.id == 1).with_for_update())
                original = executor.submit(self.post, batch)
                self.wait_for_blocked("%FROM feed_head%FOR UPDATE%")
                retry = executor.submit(self.post, batch)
                conflicting = executor.submit(self.post, changed)
                self.wait_for_blocked("INSERT INTO batches%", count=2)
                self.assertEqual(self.state(), (0, 0, 0, 0))

            self.assert_receipt(original.result(timeout=10), batch, "accepted", 2)
            self.assert_receipt(retry.result(timeout=10), batch, "duplicate", 0)
            self.assert_error(conflicting.result(timeout=10), 409, "batch_conflict")
        self.assertEqual(self.state(), (1, 2, 2, 2))

    def test_concurrent_sample_conflict_rolls_back_losing_package(self):
        first = package(point(), point("vm-a"))
        second = package(point("vm-a"), point("independent"), point())
        with ThreadPoolExecutor(max_workers=2) as executor:
            with Session(self.engine) as db, db.begin():
                db.execute(select(FeedHead).where(FeedHead.id == 1).with_for_update())
                accepted = executor.submit(self.post, first)
                self.wait_for_blocked("%FROM feed_head%FOR UPDATE%")
                conflicting = executor.submit(self.post, second)
                self.wait_for_blocked("INSERT INTO samples%")

            self.assert_receipt(accepted.result(timeout=10), first, "accepted", 2)
            self.assert_error(conflicting.result(timeout=10), 409, "sample_conflict")
        self.assertEqual(self.state(), (1, 2, 2, 2))

    def test_concurrent_publication_waits_for_previous_commit(self):
        with self.engine.begin() as db:
            db.exec_driver_sql("""
                CREATE FUNCTION pause_first_event() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.sequence = 1 THEN
                        PERFORM pg_advisory_xact_lock(48321);
                    END IF;
                    RETURN NEW;
                END;
                $$
            """)
            db.exec_driver_sql("""
                CREATE TRIGGER pause_first_event BEFORE INSERT ON metric_events
                FOR EACH ROW EXECUTE FUNCTION pause_first_event()
            """)
        first = package(point(), point("vm-a"))
        earlier = NOW - timedelta(seconds=1)
        second = package(point("vm-b", earlier), source_id="agent-b")
        with ThreadPoolExecutor(max_workers=2) as executor:
            with self.engine.begin() as db:
                db.exec_driver_sql("SELECT pg_advisory_xact_lock(48321)")
                publishing = executor.submit(self.post, first)
                self.wait_for_blocked("INSERT INTO metric_events%")
                waiting = executor.submit(self.post, second, AGENT_B_TOKEN)
                self.wait_for_blocked("%FROM feed_head%FOR UPDATE%")
                self.assertEqual(self.state(), (0, 0, 0, 0))

            self.assert_receipt(publishing.result(timeout=10), first, "accepted", 2)
            self.assert_receipt(waiting.result(timeout=10), second, "accepted", 1)
        self.assertEqual(self.state(), (2, 3, 3, 3))
        self.assertEqual(self.events(), [
            (1, "agent-a", "vm-a.app", NOW),
            (2, "agent-a", "vm-a", NOW),
            (3, "agent-b", "vm-b", earlier),
        ])


class AgentIntegrationTest(PostgresApiTest):
    now = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(patch("backend.database.get_engine", return_value=self.engine))
        self.enterContext(patch.dict(os.environ, {
            "AGENT_A_TOKEN": AGENT_A_TOKEN,
            "AGENT_B_TOKEN": AGENT_B_TOKEN,
            "AGENT_SIM_TOKEN": "test-sim",
        }))

    def inventory(self) -> dict[str, dict]:
        response = self.client.get("/api/v1/objects")
        self.assertEqual(response.status_code, 200, response.text)
        items = response.json()["items"]
        self.assertEqual([item["id"] for item in items], sorted({item["id"] for item in items}))
        return {item["id"]: item for item in items}

    def test_seed_and_real_agent_workflow(self) -> None:
        self.assertEqual(self.client.get("/readyz").json()["reason"], "sources_missing")
        with ThreadPoolExecutor(max_workers=2) as executor:
            runs = [executor.submit(seed.seed_catalog) for _ in range(2)]
            for run in runs:
                run.result(timeout=10)
        self.assertEqual(self.client.get("/readyz").status_code, 200)
        catalog = self.inventory()
        self.assertEqual(len(catalog), 13)
        for side in ("a", "b"):
            self.assertIsNone(catalog[f"dc-{side}"]["parent_id"])
            self.assertEqual(catalog[f"rack-{side}"]["parent_id"], f"dc-{side}")
            self.assertEqual(catalog[f"host-{side}"]["parent_id"], f"rack-{side}")
            self.assertEqual(catalog[f"vm-{side}"]["parent_id"], f"host-{side}")
            self.assertEqual(catalog[f"vm-{side}"]["source_id"], f"agent-{side}")
        self.assertEqual(catalog["vm-sim"]["parent_id"], "host-a")
        for suffix in ("api", "empty", "stale", "stopped"):
            obj = catalog[f"vm-sim.{suffix}"]
            self.assertEqual((obj["parent_id"], obj["source_id"]), ("vm-sim", "sim"))

        batch = {
            "source_id": "agent-a",
            "batch_id": "4cd8857e-8e7e-4ebf-b088-f13dd0ed69e6",
            "samples": [
                {
                    "object_id": "vm-a",
                    "observed_at": "2026-12-14T06:00:00Z",
                    "runtime_state": "running",
                    "cpu_pct": 24.5,
                    "memory_used_bytes": 2147483648,
                },
                {
                    "object_id": "vm-a.nginx",
                    "observed_at": "2026-12-14T06:00:00Z",
                    "runtime_state": "running",
                    "cpu_pct": 3.2,
                    "memory_used_bytes": 52428800,
                },
            ],
        }
        self.assert_error(self.post(batch), 404, "object_unknown")
        self.assertEqual(self.state(), (0, 0, 0, 0))
        self.assertEqual(self.register("vm-a.nginx", "nginx").status_code, 200)
        self.assert_error(self.post(batch, AGENT_B_TOKEN), 403, "forbidden")
        self.assert_receipt(self.post(batch), batch, "accepted", 2)
        seed.seed_catalog()
        self.assert_receipt(self.post(batch), batch, "duplicate", 0)
        self.assertEqual(self.inventory()["vm-a.nginx"]["name"], "nginx")
        for sample in batch["samples"]:
            path = "/api/v1/objects/" + sample["object_id"]
            latest = self.client.get(path + "/latest").json()
            self.assertEqual(latest["sample"], sample)
            self.assertEqual(latest["status"], "ok")
            history = self.client.get(path + "/history", params={
                "start": sample["observed_at"], "end": "2026-12-14T06:00:01Z",
            })
            self.assertEqual(history.json(), {"items": [sample], "next_after": None})

        echo = self.register("vm-b.echo", "Echo", AGENT_B_TOKEN, "agent-b")
        self.assertEqual(echo.json()["parent_id"], "vm-b")
        stopped = point("vm-b.echo", self.now)
        stopped.update(runtime_state="stopped", cpu_pct=None, memory_used_bytes=None)
        second = package(point("vm-b", self.now), stopped, source_id="agent-b")
        self.assert_receipt(self.post(second, AGENT_B_TOKEN), second, "accepted", 2)
        sim = package(
            point("vm-sim.api", self.now, 90),
            point("vm-sim.stale", self.now - timedelta(seconds=21)),
            {**stopped, "object_id": "vm-sim.stopped"},
            source_id="sim",
        )
        self.assert_receipt(self.post(sim, "test-sim"), sim, "accepted", 3)
        for object_id, status in (
            ("vm-b.echo", "stopped"), ("vm-sim.stopped", "stopped"),
            ("vm-sim.api", "high_cpu"), ("vm-sim.empty", "no_data"),
            ("vm-sim.stale", "no_data"),
        ):
            data = self.client.get(f"/api/v1/objects/{object_id}/latest").json()
            self.assertEqual(data["status"], status)
            self.assertEqual(data["sample"] is None, object_id == "vm-sim.empty")

        feed = self.client.get("/api/v1/events", headers={
            "Authorization": f"Bearer {WORKER_TOKEN}",
        }).json()
        self.assertEqual(feed["next_cursor"], 7)
        self.assertEqual([e["sample"] for e in feed["items"][:2]], batch["samples"])
        self.assertEqual([e["source_id"] for e in feed["items"]],
                         ["agent-a"] * 2 + ["agent-b"] * 2 + ["sim"] * 3)
        self.assertEqual(self.state(), (3, 7, 7, 7))

    def test_legacy_upgrade_preserves_measurements_and_rolls_back_on_conflict(self) -> None:
        with Session(self.engine) as db, db.begin():
            for oid, kind, parent in (
                ("dc-a", "datacenter", None), ("rack-a", "rack", "dc-a"),
                ("server-a", "server", "rack-a"), ("vm-a", "vm", "server-a"),
                ("vm-b", "vm", "server-a"), ("vm-sim", "vm", "server-a"),
                ("vm-a.web-check", "container", "vm-a"),
            ):
                db.add(Object(id=oid, kind=kind, parent_id=parent, name=oid))
                db.flush()
            db.add(Source(id="agent-a", vm_id="vm-a", interval_seconds=3600,
                          credential_hash=hash_token(AGENT_A_TOKEN)))
        batch = package(point("vm-a.web-check", self.now))
        self.assert_receipt(self.post(batch), batch, "accepted", 1)
        original = self.inventory()
        with patch.dict(os.environ, {"AGENT_A_TOKEN": "different"}):
            with self.assertRaisesRegex(ValueError, "AGENT_A_TOKEN"):
                seed.seed_catalog()
        self.assertEqual(self.inventory(), original)
        seed.seed_catalog()
        current = self.inventory()
        self.assertEqual(current["vm-b"]["parent_id"], "host-b")
        for vm in ("vm-a", "vm-sim"):
            self.assertEqual(current[vm]["parent_id"], "host-a")
        self.assertEqual(current["vm-a.web-check"], original["vm-a.web-check"])
        self.assert_receipt(self.post(batch), batch, "duplicate", 0)
        self.assertEqual(self.state(), (1, 1, 1, 1))
        data = self.client.get("/api/v1/objects/vm-a.web-check/latest").json()
        self.assertEqual(data["interval_seconds"], 3600)
        self.assertEqual(data["sample"]["cpu_pct"], 25)

    def test_seed_refuses_to_change_container_owner(self) -> None:
        seed.seed_catalog()
        with Session(self.engine) as db, db.begin():
            db.get(Object, "vm-sim.api").parent_id = "vm-b"
        with self.assertRaisesRegex(ValueError, "vm-sim.api"):
            seed.seed_catalog()
        self.assertEqual(self.inventory()["vm-sim.api"]["parent_id"], "vm-b")

    def test_reject_ambiguous_headers_and_invalid_bodies(self) -> None:
        seed.seed_catalog()
        headers = [("Authorization", f"Bearer {token}") for token in (AGENT_A_TOKEN, AGENT_B_TOKEN)]
        response = self.client.post(URL, json=package(point("vm-a")), headers=headers)
        self.assert_error(response, 401, "unauthorized")
        headers = {"Authorization": f"Bearer {AGENT_A_TOKEN}", "Content-Type": "application/json"}
        for content in (b"\xff", b" " * (1024 * 1024 + 1), iter([b" " * 600000] * 2)):
            response = self.client.post(URL, content=content, headers=headers)
            self.assert_error(response, 422, "validation_error")
        self.assertEqual(self.state(), (0, 0, 0, 0))

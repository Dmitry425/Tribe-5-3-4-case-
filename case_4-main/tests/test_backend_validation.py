import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import seed
from backend.security import validate_token, hash_token
from backend.models import Base, FeedHead, Object, Source
from contracts.v1.models import Batch, Inventory
from simulator import replay


ROOT = Path(__file__).resolve().parents[1]
TEST_TOKENS = {
    "WORKER_TOKEN": "test-only-worker",
    "OPERATOR_TOKEN": "test-only-operator",
    "AGENT_A_TOKEN": "test-only-agent-a",
    "AGENT_B_TOKEN": "test-only-agent-b",
    "AGENT_SIM_TOKEN": "test-only-sim",
}


class CatalogValidationTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        with self.sessions.begin() as session:
            session.add(FeedHead(id=1, last_sequence=0))
        session_patch = patch.object(seed, "SessionLocal", self.sessions)
        session_patch.start()
        self.addCleanup(session_patch.stop)
        self.addCleanup(self.engine.dispose)

    @staticmethod
    def add_hierarchy(session):
        for object_id, kind, parent_id in (
            ("dc-a", "datacenter", None),
            ("rack-a", "rack", "dc-a"),
            ("server-a", "server", "rack-a"),
            ("vm-a", "vm", "server-a"),
            ("vm-a.test", "container", "vm-a"),
        ):
            obj = Object(id=object_id, kind=kind, name=object_id, parent_id=parent_id)
            seed.validate_object(session, obj)
            session.add(obj)
            session.flush()

    def run_seed(self):
        with patch.dict(os.environ, TEST_TOKENS):
            seed.seed_objects()
            seed.seed_sources()

    def test_validate_token_rejects_empty_or_whitespace_only(self):
        for token in ("", " ", "\t  "):
            with self.subTest(token=token), self.assertRaises(ValueError):
                validate_token([token])

    def test_validate_token_rejects_whitespace_in_token(self):
        for token in (" leading", "trailing ", "in ternal", "in\tternal"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                validate_token([token])

    def test_validate_token_rejects_duplicates(self):
        with self.assertRaises(ValueError):
            validate_token(["test-a", "test-b", "test-a"])

    def test_validate_token_accepts_distinct_tokens(self):
        self.assertIsNone(validate_token(list(TEST_TOKENS.values())))

    def test_validate_object_accepts_complete_hierarchy(self):
        with self.sessions() as session:
            self.add_hierarchy(session)
            self.assertEqual(session.scalar(select(Object).where(Object.id == "vm-a.test")).parent_id, "vm-a")

    def test_validate_object_rejects_unknown_kind(self):
        with self.sessions() as session, self.assertRaises(ValueError):
            seed.validate_object(session, Object(id="unknown", name="Unknown", kind="switch", parent_id=None))

    def test_validate_object_rejects_missing_parent(self):
        with self.sessions() as session:
            for parent_id in (None, "absent"):
                with self.subTest(parent_id=parent_id), self.assertRaises(ValueError):
                    seed.validate_object(session, Object(id="rack-test", name="Rack", kind="rack", parent_id=parent_id))

    def test_validate_object_rejects_wrong_parent_kind(self):
        with self.sessions() as session:
            self.add_hierarchy(session)
            with self.assertRaises(ValueError):
                seed.validate_object(session, Object(id="vm-test", name="VM", kind="vm", parent_id="rack-a"))

    def test_validate_object_datacenter_parent_rule(self):
        with self.sessions() as session:
            self.add_hierarchy(session)
            self.assertIsNone(seed.validate_object(session, session.get(Object, "dc-a")))
            with self.assertRaises(ValueError):
                seed.validate_object(session, Object(id="dc-test", name="DC", kind="datacenter", parent_id="dc-a"))

    def test_validate_source_accepts_vm(self):
        with self.sessions() as session:
            self.add_hierarchy(session)
            source = Source(id="test-source", vm_id="vm-a", interval_seconds=10, credential_hash="test-hash")
            self.assertIsNone(seed.validate_source(session, source))

    def test_validate_source_rejects_missing_or_non_vm_object(self):
        with self.sessions() as session:
            self.add_hierarchy(session)
            for vm_id in ("absent", "server-a", "vm-a.test"):
                with self.subTest(vm_id=vm_id), self.assertRaises(ValueError):
                    seed.validate_source(session, Source(id="test-source", vm_id=vm_id,
                                                         interval_seconds=10, credential_hash="test-hash"))

    def test_seed_is_idempotent(self):
        self.run_seed()
        with self.sessions.begin() as session:
            head = session.get(FeedHead, 1)
            self.assertEqual(head.last_sequence, 0)
            head.last_sequence = 42
            session.get(Source, "sim").interval_seconds = 42
            first_objects = {obj.id: (obj.kind, obj.parent_id) for obj in session.scalars(select(Object))}
            first_sources = {source.id: (source.vm_id, source.interval_seconds, source.credential_hash)
                             for source in session.scalars(select(Source))}
            self.assertIn("vm-sim.api", first_objects)
            self.assertEqual(len(first_sources), 3)

        self.run_seed()
        with self.sessions() as session:
            self.assertEqual({obj.id: (obj.kind, obj.parent_id) for obj in session.scalars(select(Object))},
                             first_objects)
            self.assertEqual({source.id: (source.vm_id, source.interval_seconds, source.credential_hash)
                              for source in session.scalars(select(Source))}, first_sources)
            self.assertEqual([head.id for head in session.scalars(select(FeedHead))], [1])
            self.assertEqual(session.get(FeedHead, 1).last_sequence, 42)

    def test_seed_rejects_wrong_vm_and_rolls_back_new_source(self):
        self.run_seed()
        with self.sessions.begin() as session:
            session.delete(session.get(Source, "agent-a"))
            session.flush()
            session.get(Source, "agent-b").vm_id = "vm-a"

        with (
            patch.dict(os.environ, TEST_TOKENS),
            self.assertRaisesRegex(ValueError, r"agent-b.*vm-a.*vm-b"),
        ):
            seed.seed_sources()

        with self.sessions() as session:
            self.assertIsNone(session.get(Source, "agent-a"))
            self.assertEqual(session.get(Source, "agent-b").vm_id, "vm-a")

    def test_seed_rejects_two_agents_with_swapped_vms(self):
        self.run_seed()
        with self.sessions.begin() as session:
            session.add(Object(id="vm-temp", kind="vm", name="Temporary", parent_id="host-a"))
            agent_a = session.get(Source, "agent-a")
            agent_b = session.get(Source, "agent-b")
            agent_a.vm_id = "vm-temp"
            session.flush()
            agent_b.vm_id = "vm-a"
            session.flush()
            agent_a.vm_id = "vm-b"

        with (
            patch.dict(os.environ, TEST_TOKENS),
            self.assertRaisesRegex(ValueError, r"agent-a.*vm-b.*vm-a"),
        ):
            seed.seed_sources()

        with self.sessions() as session:
            self.assertEqual(session.get(Source, "agent-a").vm_id, "vm-b")
            self.assertEqual(session.get(Source, "agent-b").vm_id, "vm-a")

    def test_seed_reports_changed_secret_and_rolls_back_new_sources(self):
        self.run_seed()
        with self.sessions.begin() as session:
            session.delete(session.get(Source, "agent-a"))
            session.get(Source, "sim").interval_seconds = 42

        with patch.dict(os.environ, {**TEST_TOKENS, "AGENT_SIM_TOKEN": "replacement"}):
            with self.assertRaisesRegex(ValueError, "AGENT_SIM_TOKEN"):
                seed.seed_sources()

        with self.sessions() as session:
            self.assertIsNone(session.get(Source, "agent-a"))
            self.assertEqual(session.get(Source, "sim").credential_hash, hash_token(TEST_TOKENS["AGENT_SIM_TOKEN"]))
            self.assertEqual(session.get(Source, "sim").interval_seconds, 42)

    def test_seed_rejects_duplicate_configured_tokens(self):
        for first, second in (
            ("AGENT_A_TOKEN", "AGENT_B_TOKEN"), ("WORKER_TOKEN", "OPERATOR_TOKEN"),
            ("WORKER_TOKEN", "AGENT_SIM_TOKEN"), ("OPERATOR_TOKEN", "AGENT_A_TOKEN"),
        ):
            with self.subTest(first=first, second=second):
                with patch.dict(os.environ, {**TEST_TOKENS, first: TEST_TOKENS[second]}):
                    with self.assertRaises(ValueError):
                        seed.seed_sources()
        with self.sessions() as session:
            self.assertEqual(list(session.scalars(select(Source))), [])

    def test_seed_checks_stored_tokens_outside_seed_catalog(self):
        self.run_seed()
        with self.sessions.begin() as session:
            session.add(Object(id="vm-extra", kind="vm", name="Extra", parent_id="host-a"))
            session.flush()
            session.add(Source(id="extra", vm_id="vm-extra", interval_seconds=10,
                               credential_hash=hash_token("extra-agent-token")))
        with patch.dict(os.environ, {**TEST_TOKENS, "WORKER_TOKEN": "extra-agent-token"}):
            with self.assertRaisesRegex(ValueError, "extra"):
                seed.seed_sources()

    def test_database_rejects_duplicate_agent_hash(self):
        self.run_seed()
        with self.sessions() as session:
            session.get(Source, "agent-a").credential_hash = session.get(Source, "sim").credential_hash
            with self.assertRaises(IntegrityError):
                session.flush()

    def test_simulator_identifiers_match_contract_and_seed(self):
        self.run_seed()
        batch = Batch.model_validate_json((ROOT / "contracts/v1/examples/batch.json").read_text(encoding="utf-8"))
        responses = json.loads((ROOT / "contracts/v1/examples/responses.json").read_text(encoding="utf-8"))
        inventory = Inventory.model_validate(responses["objects"])
        contract_objects = {obj.id: obj for obj in inventory.items}
        sample_ids = {sample.object_id for sample in batch.samples}
        self.assertEqual(batch.source_id, "sim")
        self.assertEqual(sample_ids, {"vm-sim.api"})

        with self.sessions() as session:
            source = session.get(Source, batch.source_id)
            self.assertIsNotNone(source)
            self.assertEqual(source.vm_id, "vm-sim")
            self.assertEqual(session.get(Object, source.vm_id).kind, "vm")
            for object_id in sample_ids:
                obj = session.get(Object, object_id)
                self.assertIsNotNone(obj)
                self.assertEqual((obj.kind, obj.parent_id), ("container", source.vm_id))
                self.assertEqual((contract_objects[object_id].parent_id, contract_objects[object_id].source_id),
                                 (source.vm_id, source.id))

        paths = []
        sent_batches = []

        def fake_request(_url, path, _token=None, body=None):
            paths.append(path)
            if path.endswith("/settings"):
                return {"interval_seconds": 10}
            if path.endswith("/latest"):
                return {"sample": None}
            if path == "metrics/batches":
                sent_batches.append(Batch.model_validate(body))
                return {"result": "accepted"}
            self.fail(f"Unexpected simulator request: {path}")

        with patch.object(replay, "request", side_effect=fake_request), \
             patch.object(sys, "argv", ["replay"]), \
             patch.dict(os.environ, {"ZUNAMI_SIM_TOKEN": "test-only-sim"}), \
             redirect_stdout(StringIO()):
            replay.main()

        self.assertEqual(paths[:2], [f"sources/{batch.source_id}/settings",
                                      f"objects/{next(iter(sample_ids))}/latest"])
        self.assertEqual(len(sent_batches), len(replay.STEPS))
        self.assertEqual({body.source_id for body in sent_batches}, {batch.source_id})
        self.assertEqual({sample.object_id for body in sent_batches for sample in body.samples}, sample_ids)


if __name__ == "__main__":
    unittest.main()

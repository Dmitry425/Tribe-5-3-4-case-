import json
import os
import unittest
from pathlib import Path
from typing import Annotated
from unittest.mock import Mock, patch

from fastapi import Depends, FastAPI, Query
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import get_db
from backend.main import app
from backend.models import Base, Object, Source
from backend.security import (
    CurrentIdentity, hash_token, require_owned_batch, require_roles, require_settings_reader,
    require_source_owner,
)
from contracts.v1.models import Batch, Error

BATCH = json.loads((Path(__file__).resolve().parents[1] / "contracts/v1/examples/batch.json").read_text("utf-8"))
WORKER = "test-worker"
OPERATOR = "test-operator"
STARTUP_ENV = {
    "DB_PASSWORD": "test-db-password",
    "WORKER_TOKEN": WORKER,
    "OPERATOR_TOKEN": OPERATOR,
}


class BackendAuthTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"WORKER_TOKEN": WORKER, "OPERATOR_TOKEN": OPERATOR})
        env.start()
        self.addCleanup(env.stop)
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        with sessions.begin() as session:
            for source_id in ("sim", "b", "operator"):
                vm = Object(id=f"vm-{source_id}", name=source_id, kind="vm", parent_id=None)
                session.add(vm)
                session.flush()
                session.add(Source(id=source_id, vm_id=vm.id, interval_seconds=10,
                                   credential_hash=hash_token(f"test-agent-{source_id}")))

        def test_db():
            with sessions() as session:
                yield session

        probe = FastAPI(exception_handlers=app.exception_handlers.copy())
        probe.dependency_overrides[get_db] = test_db

        @probe.get("/identity")
        def whoami(identity: CurrentIdentity):
            return identity

        @probe.post("/batches")
        def batch(body: Batch = Depends(require_owned_batch)):
            return body.source_id

        @probe.put("/sources/{source_id}/containers", dependencies=[Depends(require_source_owner)])
        @probe.get("/sources/{source_id}/settings", dependencies=[Depends(require_settings_reader)])
        @probe.put("/sources/{source_id}/settings", dependencies=[Depends(require_roles("operator"))])
        def allowed():
            return True

        @probe.get("/events", dependencies=[Depends(require_roles("worker"))])
        def events(limit: Annotated[int, Query(ge=1)] = 100):
            return limit

        self.api = TestClient(probe)
        self.addCleanup(self.api.close)

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        error = Error.model_validate(response.json())
        self.assertEqual(error.code, code)
        self.assertTrue(error.message)
        if status in (401, 403):
            self.assertEqual(error.details, [])
        self.assertEqual(response.headers.get("WWW-Authenticate"), "Bearer" if status == 401 else None)
        return error

    def test_identity(self):
        for token, role, owner in (
            ("test-agent-sim", "agent", "sim"), ("test-agent-operator", "agent", "operator"),
            (WORKER, "worker", None), (OPERATOR, "operator", None),
        ):
            with self.subTest(role=role, owner=owner):
                response = self.api.get("/identity", headers={"Authorization": f"bearer {token}"})
                self.assertEqual(response.json(), {"role": role, "source_id": owner})

    def test_permission_matrix(self):
        tokens = (None, "unknown", "test-agent-sim", "test-agent-b", WORKER, OPERATOR)
        for method, path, body, statuses in (
            ("POST", "/batches", BATCH, (401, 401, 200, 403, 403, 403)),
            ("PUT", "/sources/sim/containers", None, (401, 401, 200, 403, 403, 403)),
            ("GET", "/sources/sim/settings", None, (401, 401, 200, 403, 403, 200)),
            ("PUT", "/sources/sim/settings", None, (401, 401, 403, 403, 403, 200)),
            ("GET", "/events", None, (401, 401, 403, 403, 200, 403)),
        ):
            for token, status in zip(tokens, statuses, strict=True):
                with self.subTest(method=method, path=path, token=token):
                    headers = {"Authorization": f"Bearer {token}"} if token else {}
                    kwargs = {"json": body} if body is not None else {}
                    response = self.api.request(method, path, headers=headers, **kwargs)
                    if status == 200:
                        self.assertEqual(response.status_code, status, response.text)
                    else:
                        self.assert_error(response, status, "unauthorized" if status == 401 else "forbidden")

    def test_malformed_authorization(self):
        for value in ("Basic abc", "Bearer", "Bearer ", "Bearer test-agent-sim extra", "Bearer test\tagent"):
            with self.subTest(value=value):
                self.assert_error(self.api.get("/identity", headers={"Authorization": value}), 401, "unauthorized")

    def test_ambiguous_stored_token_cannot_authenticate(self):
        for name in ("WORKER_TOKEN", "OPERATOR_TOKEN"):
            with self.subTest(name=name), patch.dict(os.environ, {name: "test-agent-sim"}):
                result = self.api.get("/identity", headers={"Authorization": "Bearer test-agent-sim"})
                self.assert_error(result, 401, "unauthorized")

    def test_invalid_query_has_contract_details(self):
        response = self.api.get("/events?limit=0", headers={"Authorization": f"Bearer {WORKER}"})
        error = self.assert_error(response, 422, "validation_error")
        self.assertEqual([issue.field for issue in error.details], ["query.limit"])

    def test_invalid_body_and_path_have_contract_details(self):
        bad_sample = {**BATCH["samples"][0], "cpu_pct": 101}
        headers = {"Authorization": "Bearer test-agent-sim"}
        response = self.api.post("/batches", json={**BATCH, "samples": [bad_sample]}, headers=headers)
        error = self.assert_error(response, 422, "validation_error")
        self.assertEqual([issue.field for issue in error.details], ["body.samples.0.cpu_pct"])
        self.assertTrue(error.details[0].message)
        response = self.api.get("/sources/INVALID/settings", headers=headers)
        error = self.assert_error(response, 422, "validation_error")
        self.assertEqual([issue.field for issue in error.details], ["path.source_id"])


class HealthTest(unittest.TestCase):
    def test_public_health_without_database_or_credentials(self):
        with (
            patch.dict(os.environ, STARTUP_ENV, clear=True),
            patch("backend.database.get_engine", side_effect=AssertionError),
        ):
            with TestClient(app) as client:
                with patch.dict(os.environ, {}, clear=True):
                    response = client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_invalid_configuration_prevents_startup_without_exposing_values(self):
        invalid_cases = (
            ("DB_PASSWORD", None),
            ("DB_HOST", ""),
            ("DB_NAME", ""),
            ("DB_USER", ""),
            ("DB_PORT", "malformed-private-value"),
            ("DB_PORT", "65536"),
            ("WORKER_TOKEN", None),
            ("WORKER_TOKEN", " "),
            ("OPERATOR_TOKEN", "malformed-private value"),
            ("OPERATOR_TOKEN", WORKER),
        )
        for name, value in invalid_cases:
            with self.subTest(name=name, value=value):
                settings = STARTUP_ENV.copy()
                if value is None:
                    del settings[name]
                else:
                    settings[name] = value
                with (
                    patch.dict(os.environ, settings, clear=True),
                    patch("backend.database.get_engine", side_effect=AssertionError),
                    self.assertRaisesRegex(ValueError, name) as failure,
                    TestClient(app),
                ):
                    self.fail("Application started with invalid configuration")
                for secret in (*STARTUP_ENV.values(), "malformed-private"):
                    self.assertNotIn(secret, str(failure.exception))

    def test_database_failure_only_affects_readiness(self):
        session = Mock(spec=Session)
        session.execute.side_effect = OperationalError(
            "connect", None, RuntimeError("private connection details")
        )
        with (
            patch.dict(os.environ, STARTUP_ENV, clear=True),
            patch.dict(app.dependency_overrides, {get_db: lambda: session}),
            TestClient(app) as client,
        ):
            ready = client.get("/readyz")
            health = client.get("/healthz")
        self.assertEqual(ready.status_code, 503)
        self.assertEqual(ready.json(), {
            "status": "not_ready", "reason": "database_unavailable",
        })
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})

    def test_readiness_reports_invalid_service_tokens(self):
        session = Mock(spec=Session)
        with (
            patch.dict(os.environ, STARTUP_ENV, clear=True),
            patch.dict(app.dependency_overrides, {get_db: lambda: session}),
            TestClient(app) as client,
            patch.dict(os.environ, {"WORKER_TOKEN": OPERATOR}),
        ):
            ready = client.get("/readyz")
        self.assertEqual(ready.status_code, 503)
        self.assertEqual(ready.json(), {
            "status": "not_ready", "reason": "invalid_service_tokens",
        })
        session.execute.assert_not_called()

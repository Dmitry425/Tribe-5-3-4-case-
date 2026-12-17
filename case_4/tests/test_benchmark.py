import asyncio
import csv
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

import httpx2
from pydantic import ValidationError

from contracts.v1.models import Batch
from simulator.benchmark.report import export, summarize
from simulator.benchmark.scenario import SIZES, Scenario, batches, inventory
from simulator.benchmark.stand import environment
from simulator.benchmark.traffic import Attempt, Measurement, measure, register, send


STAMP = datetime(2026, 1, 1, tzinfo=timezone.utc)
TOKENS = {"agent-a": "token-a", "agent-b": "token-b"}


class ScenarioTests(unittest.TestCase):
    def test_isolation_ignores_existing_database_and_service_secrets(self):
        with patch.dict(os.environ, {
            "DB_HOST": "production", "DB_NAME": "main", "DB_PASSWORD": "old",
            "PGHOSTADDR": "192.0.2.1", "PGSERVICE": "main", "PGDATA": "/db",
            "AGENT_A_TOKEN": "old", "ZUNAMI_WRITE_TEST_DATABASE_URL": "main",
        }):
            env = environment()
        self.assertEqual(env["DB_HOST"], "127.0.0.1")
        self.assertEqual(env["DB_NAME"], "zunami_bench")
        self.assertNotEqual(env["DB_PASSWORD"], "old")
        self.assertNotEqual(env["AGENT_A_TOKEN"], "old")
        self.assertEqual(env["PYTHON_DOTENV_DISABLED"], "1")
        for key in ("PGHOSTADDR", "PGSERVICE", "PGDATA", "ZUNAMI_WRITE_TEST_DATABASE_URL"):
            self.assertNotIn(key, env)

    def test_all_sizes_have_two_owners_unique_points_and_partial_batches(self):
        for size in SIZES:
            scenario = Scenario(objects=size, batch_size=47)
            objects = inventory(scenario)
            ids = set()
            for batch in batches(scenario, objects, 0, STAMP):
                self.assertEqual(Batch.model_validate_json(batch.model_dump_json()), batch)
                self.assertLessEqual(len(batch.samples), 47)
                for sample in batch.samples:
                    self.assertIn(sample.object_id, objects[batch.source_id])
                    ids.add(sample.object_id)
            self.assertEqual(len(ids), size)
            self.assertEqual(len(objects["agent-a"]), size // 2)

    def test_seed_profiles_and_vm_budget(self):
        def generate(seed: int, profile: str, cycle: int = 0) -> list:
            scenario = Scenario(objects=1000, seed=seed, profile=profile)
            return next(batches(scenario, inventory(scenario), cycle, STAMP)).samples

        normal = generate(123, "normal")
        critical = generate(123, "critical")
        self.assertEqual(normal, generate(123, "normal"))
        self.assertNotEqual(normal, generate(124, "normal"))
        self.assertNotEqual(normal, generate(123, "normal", 1))
        self.assertGreaterEqual(critical[0].cpu_pct, 85)
        self.assertTrue(any(sample.runtime_state == "stopped" for sample in normal))
        for group in (normal, critical):
            self.assertLessEqual(sum(sample.cpu_pct or 0 for sample in group), 100)
            for sample in group:
                if sample.runtime_state == "stopped":
                    self.assertIsNone(sample.cpu_pct)
                    self.assertIsNone(sample.memory_used_bytes)

    def test_invalid_load_rejected_before_start(self):
        for values in (
            {"batch_size": 0}, {"batch_size": 501}, {"interval": float("nan")},
            {"parallel": 0}, {"interval": 0}, {"cycles": 0}, {"warmup": -1},
        ):
            with self.assertRaises(ValidationError):
                Scenario(objects=100, **values)
        self.assertEqual(Scenario(objects=100, interval=0.1).source_interval, 10)


class TrafficTests(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_replay_same_bytes_and_bearer(self):
        active = 0
        peak = 0
        seen = {}

        async def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            await asyncio.sleep(0)
            active -= 1
            batch = Batch.model_validate_json(request.content)
            token = TOKENS[batch.source_id]
            self.assertEqual(request.headers["Authorization"], f"Bearer {token}")
            replay = batch.batch_id in seen
            if replay:
                self.assertEqual(seen[batch.batch_id], request.content)
            seen[batch.batch_id] = request.content
            return httpx2.Response(200, json={
                "batch_id": str(batch.batch_id),
                "result": "duplicate" if replay else "accepted",
                "inserted_samples": 0 if replay else len(batch.samples),
            })

        scenario = Scenario(
            objects=100, cycles=1, batch_size=10, parallel=3, interval=0.001,
            repeat_every=2,
        )
        async with httpx2.AsyncClient(
            base_url="http://test", transport=httpx2.MockTransport(handler),
        ) as client:
            result = await measure(client, scenario, inventory(scenario), TOKENS, "w", 1)
        self.assertEqual(peak, 3)
        summary = summarize(scenario, result, 100, 100)
        self.assertTrue(summary["verified"])
        self.assertEqual(summary["outcomes"], {"accepted": 10, "duplicate": 5})
        self.assertEqual(summary["sent_samples"], 150)
        self.assertEqual(summary["saved_samples"], 100)
        self.assertFalse(summarize(scenario, result, 99, 100)["verified"])
        self.assertFalse(summarize(scenario, result, 100, 99)["verified"])

    async def test_registration_rejects_foreign_parent(self):
        def handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.path.endswith("/settings"):
                self.assertEqual(request.headers["Authorization"], "Bearer operator")
                settings = {"source_id": "agent-a", "interval_seconds": 10}
                return httpx2.Response(200, json=settings)
            return httpx2.Response(200, json={
                "id": "vm-a.synthetic-0000", "parent_id": "vm-b",
                "source_id": "agent-a", "kind": "container",
                "name": "SYNTHETIC vm-a.synthetic-0000",
            })

        scenario = Scenario(objects=100, parallel=1)
        async with httpx2.AsyncClient(
            base_url="http://test", transport=httpx2.MockTransport(handler),
        ) as client:
            with self.assertRaisesRegex(RuntimeError, "registration"):
                await register(client, scenario, inventory(scenario), TOKENS, "operator")

    async def test_http_timeout_and_invalid_receipts_are_errors(self):
        scenario = Scenario(objects=100, cycles=1)
        batch = next(batches(scenario, inventory(scenario), 0, STAMP))
        responses = iter([
            httpx2.Response(403), httpx2.Response(200, content=b"bad"),
            httpx2.Response(200, json={
                "batch_id": str(batch.batch_id), "result": "accepted", "inserted_samples": 1,
            }),
            httpx2.Response(200, json={
                "batch_id": "00000000-0000-0000-0000-000000000000",
                "result": "accepted", "inserted_samples": 50,
            }),
        ])

        def handler(request: httpx2.Request) -> httpx2.Response:
            response = next(responses, None)
            if response is None:
                raise httpx2.ReadTimeout("timeout")
            return response

        attempts = []
        async with httpx2.AsyncClient(
            base_url="http://test", transport=httpx2.MockTransport(handler),
        ) as client:
            for _ in range(5):
                attempts.append(await send(client, batch, b"{}", "token", 0, 0, False))
        result = Measurement("test", 2, attempts, [], 0, 0)
        summary = summarize(scenario, result, 50, 50)
        self.assertEqual(summary["http_statuses"], {"403": 1, "200": 3})
        self.assertEqual(summary["no_response"], 1)
        self.assertEqual(summary["error_percent"], 100)
        self.assertEqual(summary["acknowledged_samples"], 0)
        self.assertEqual(summary["metrics_per_second"], 25)
        self.assertFalse(summary["verified"])


class ReportTests(unittest.TestCase):
    def test_percentiles_rates_and_comparison(self):
        scenario = Scenario(objects=100, cycles=1, batch_size=1)
        attempts = []
        for i, batch in enumerate(batches(scenario, inventory(scenario), 0, STAMP), 1):
            attempts.append(Attempt(
                0, batch.batch_id, batch.source_id, 1, False, 0, i, 200, "accepted", 1,
            ))
        result = Measurement("test", 4, attempts, [3, 5], 0, 0)
        summary = summarize(scenario, result, 100, 100)
        self.assertEqual(summary["mean_ms"], 50.5)
        self.assertEqual(summary["requests_per_second"], 25)
        self.assertEqual(summary["history_p95_ms"], 5)
        for percent in (50, 95, 99):
            self.assertEqual(summary[f"p{percent}_ms"], percent)
        with TemporaryDirectory() as root:
            run = Path(root) / "run"
            export(run, [summary], result)
            report = (run / "README.md").read_text(encoding="utf-8")
            self.assertIn("Сверка пройдена", report)
            self.assertIn("в БД 100, событий 100", report)
            self.assertIn("(attempts.csv)", report)
            self.assertIn("(history.csv)", report)
            self.assertNotIn("(samples.csv)", report)
            with (run / "attempts.csv").open(encoding="utf-8") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 100)
            comparison = Path(root) / "comparison"
            export(comparison, [summary, summary])
            data = json.loads((comparison / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(data, [summary, summary])
            report = (comparison / "README.md").read_text(encoding="utf-8")
            self.assertIn("Сравнение прогонов", report)
            self.assertNotIn("(attempts.csv)", report)
            self.assertIn("## 2. 100 объектов", report)
            ElementTree.parse(comparison / "performance.svg")
            with self.assertRaises(FileExistsError):
                export(run, [summary])

"""HTTP traffic, pacing and per-attempt observations."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import perf_counter
from uuid import UUID

import httpx2
from pydantic import ValidationError

from contracts.v1.models import Batch, Feed, HistoryPage, InfraObject, Receipt, Settings

from .scenario import SOURCES, Scenario, batches


@dataclass
class Attempt:
    cycle: int
    batch_id: UUID
    source: str
    samples: int
    replay: bool
    offset_s: float
    latency_ms: float
    status: int | None
    outcome: str
    inserted: int = 0


@dataclass
class Measurement:
    started_utc: str
    duration_s: float
    attempts: list[Attempt]
    history_ms: list[float]
    cursor: int
    overruns: int


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def register(
    client: httpx2.AsyncClient, scenario: Scenario, objects: dict[str, list[str]],
    tokens: dict[str, str], operator: str,
) -> None:
    async def put_object(source: str, object_id: str) -> None:
        name = f"SYNTHETIC {object_id}"
        response = await client.put(
            f"/api/v1/sources/{source}/containers/{object_id}",
            headers=bearer(tokens[source]), json={"name": name},
        )
        response.raise_for_status()
        obj = InfraObject.model_validate_json(response.content)
        expected = InfraObject(
            id=object_id, parent_id=SOURCES[source], kind="container",
            name=name, source_id=source,
        )
        if obj != expected:
            raise RuntimeError(f"Unexpected registration for {object_id}")

    for source, ids in objects.items():
        response = await client.put(
            f"/api/v1/sources/{source}/settings", headers=bearer(operator),
            json={"interval_seconds": scenario.source_interval},
        )
        response.raise_for_status()
        settings = Settings.model_validate_json(response.content)
        if settings != Settings(source_id=source, interval_seconds=scenario.source_interval):
            raise RuntimeError("Incorrect source settings")
        for start in range(0, len(ids), scenario.parallel):
            chunk = ids[start:start + scenario.parallel]
            await asyncio.gather(*(put_object(source, item) for item in chunk))


async def send(
    client: httpx2.AsyncClient, batch: Batch, payload: bytes, token: str,
    cycle: int, start: float, replay: bool,
) -> Attempt:
    headers = bearer(token)
    headers["Content-Type"] = "application/json"
    before = perf_counter()
    attempt = Attempt(
        cycle, batch.batch_id, batch.source_id, len(batch.samples), replay,
        before - start, 0, None, "transport_error",
    )
    try:
        response = await client.post(
            "/api/v1/metrics/batches", content=payload, headers=headers,
        )
    except httpx2.RequestError as exc:
        attempt.outcome = type(exc).__name__
        return attempt
    finally:
        attempt.latency_ms = (perf_counter() - before) * 1000

    attempt.status = response.status_code
    if response.status_code != 200:
        attempt.outcome = "http_error"
        return attempt
    attempt.outcome = "invalid_receipt"
    try:
        receipt = Receipt.model_validate_json(response.content, strict=True)
    except ValidationError:
        return attempt
    expected_result = "duplicate" if replay else "accepted"
    expected_count = 0 if replay else len(batch.samples)
    if (
        receipt.batch_id == batch.batch_id
        and receipt.result == expected_result
        and receipt.inserted_samples == expected_count
    ):
        attempt.outcome = receipt.result
        attempt.inserted = receipt.inserted_samples
    return attempt


async def history(client: httpx2.AsyncClient, object_id: str) -> float:
    end = datetime.now(timezone.utc)
    params = {"start": (end - timedelta(hours=24)).isoformat(), "end": end.isoformat()}
    before = perf_counter()
    response = await client.get(f"/api/v1/objects/{object_id}/history", params=params)
    elapsed = (perf_counter() - before) * 1000
    response.raise_for_status()
    HistoryPage.model_validate_json(response.content)
    return elapsed


async def read_feed(
    client: httpx2.AsyncClient, token: str, stop: asyncio.Event, cursor: int,
) -> int:
    while not stop.is_set():
        response = await client.get(
            "/api/v1/events", headers=bearer(token),
            params={"after": cursor, "limit": 500},
        )
        response.raise_for_status()
        page = Feed.model_validate_json(response.content)
        if page.next_cursor != cursor + len(page.items):
            raise RuntimeError("Unexpected event cursor")
        cursor = page.next_cursor
        if len(page.items) < 500:
            try:
                await asyncio.wait_for(stop.wait(), timeout=0.25)
            except TimeoutError:
                pass
    return cursor


async def measure(
    client: httpx2.AsyncClient, scenario: Scenario, objects: dict[str, list[str]],
    tokens: dict[str, str], worker: str, cycles: int, cursor: int = 0,
) -> Measurement:
    attempts: list[Attempt] = []
    history_ms: list[float] = []
    slots = asyncio.Semaphore(scenario.parallel)
    stop = asyncio.Event()
    started = datetime.now(timezone.utc).isoformat()
    start = perf_counter()

    async def write(batch: Batch, cycle: int, repeat: bool) -> None:
        async with slots:
            token = tokens[batch.source_id]
            payload = batch.model_dump_json().encode()
            first = await send(client, batch, payload, token, cycle, start, False)
            attempts.append(first)
            if repeat and first.outcome == "accepted":
                duplicate = await send(client, batch, payload, token, cycle, start, True)
                attempts.append(duplicate)

    sequence = 0
    overruns = 0
    async with asyncio.TaskGroup() as tasks:
        if scenario.read_probes:
            reader = tasks.create_task(read_feed(client, worker, stop, cursor))
        try:
            for cycle in range(cycles):
                tick = perf_counter()
                stamp = datetime.now(timezone.utc)
                async with asyncio.TaskGroup() as wave:
                    for batch in batches(scenario, objects, cycle, stamp):
                        sequence += 1
                        every = scenario.repeat_every
                        repeat = every > 0 and sequence % every == 0
                        wave.create_task(write(batch, cycle, repeat))
                    if scenario.read_probes:
                        probe = wave.create_task(history(client, objects["agent-a"][0]))
                if scenario.read_probes:
                    history_ms.append(probe.result())
                remaining = scenario.interval - (perf_counter() - tick)
                if remaining > 0:
                    await asyncio.sleep(remaining)
                else:
                    overruns += 1
        finally:
            stop.set()
    if scenario.read_probes:
        cursor = reader.result()
    return Measurement(
        started, perf_counter() - start, attempts, history_ms, cursor, overruns,
    )

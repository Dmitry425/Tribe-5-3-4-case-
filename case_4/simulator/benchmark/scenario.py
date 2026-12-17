"""Generate two independent, explicitly synthetic inventories and v1 batches."""

import math
import random
from collections.abc import Iterator
from datetime import datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from contracts.v1.models import Batch, Sample


SOURCES = {"agent-a": "vm-a", "agent-b": "vm-b"}
SIZES = (100, 1000, 2000, 3000)


class Scenario(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)

    objects: Literal[100, 1000, 2000, 3000]
    profile: Literal["normal", "critical"] = "normal"
    interval: float = Field(default=10, gt=0, le=3600)
    cycles: int = Field(default=6, ge=1)
    warmup: int = Field(default=0, ge=0)
    batch_size: int = Field(default=500, ge=1, le=500)
    parallel: int = Field(default=8, ge=1, le=128)
    seed: int = 42
    repeat_every: int = Field(default=0, ge=0)
    read_probes: bool = False
    timeout: float = Field(default=30, gt=0)

    @property
    def source_interval(self) -> int:
        # Faster or fractional ticks are a client-side stress test only.
        return max(10, math.ceil(self.interval))


def inventory(scenario: Scenario) -> dict[str, list[str]]:
    result = {}
    per_vm = scenario.objects // len(SOURCES)
    for source, vm in SOURCES.items():
        result[source] = [f"{vm}.synthetic-{i:04d}" for i in range(per_vm)]
    return result


def samples_for_vm(
    scenario: Scenario, source: str, ids: list[str], cycle: int, stamp: datetime,
) -> list[Sample]:
    # Separate stable baselines from per-tick noise. Request order never
    # consumes randomness. CPU is a share of the whole VM, even at 1500 IDs.
    baseline = random.Random(f"{scenario.seed}/{source}")
    noise = random.Random(f"{scenario.seed}/{source}/{cycle}")
    critical = scenario.profile == "critical"
    wave = math.sin(cycle / 4)
    budget = 55 + 12 * wave
    hot_cpu = 0.0
    if critical:
        hot_cpu = noise.uniform(86, 96)
        budget = 99 - hot_cpu

    weights = []
    memory = []
    for index in range(len(ids)):
        weight = baseline.lognormvariate(0, 0.9) * noise.uniform(0.7, 1.3)
        base_mib = baseline.choice((32, 64, 128, 256, 512))
        usage = base_mib * (1 + 0.08 * wave + noise.uniform(-0.04, 0.04))
        if critical:
            usage *= 1.7
        stopped = index != 0 and noise.random() < 0.01
        memory.append(None if stopped else int(usage * 1024**2))
        if stopped or (critical and index == 0):
            weight = 0.0
        weights.append(weight)

    total = sum(weights) or 1
    samples = []
    for index, object_id in enumerate(ids):
        cpu = budget * weights[index] / total
        if critical and index == 0:
            cpu = hot_cpu
        stopped = memory[index] is None
        samples.append(Sample(
            object_id=object_id,
            observed_at=stamp,
            runtime_state="stopped" if stopped else "running",
            cpu_pct=None if stopped else round(cpu, 5),
            memory_used_bytes=memory[index],
        ))
    return samples


def batches(
    scenario: Scenario, objects: dict[str, list[str]], cycle: int, stamp: datetime,
) -> Iterator[Batch]:
    by_source = {}
    for source, ids in objects.items():
        by_source[source] = samples_for_vm(scenario, source, ids, cycle, stamp)

    # Interleave the two owners, never mixing their samples in one request.
    for offset in range(0, scenario.objects // 2, scenario.batch_size):
        for source, samples in by_source.items():
            yield Batch(
                batch_id=uuid4(), source_id=source,
                samples=samples[offset:offset + scenario.batch_size],
            )

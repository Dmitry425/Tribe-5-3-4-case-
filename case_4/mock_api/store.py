"""Disposable, single-process state for contract development."""

import json
from datetime import timedelta
from pathlib import Path
from threading import RLock

from contracts.v1.models import Batch, Event, InfraObject, Latest, Receipt, Sample, Topology


EXAMPLES = Path(__file__).resolve().parents[1] / "contracts" / "v1" / "examples"
SOURCE_VMS = {"agent-a": "vm-a", "agent-b": "vm-b", "sim": "vm-sim"}


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status = status
        self.code = code
        self.message = message


class Store:
    def __init__(self, now):
        self.lock = RLock()
        self.objects = {}
        self.intervals = dict.fromkeys(SOURCE_VMS, 10)
        self.batches = {}
        self.series = {}
        self.events = []
        self.topology = Topology.model_validate(json.loads((EXAMPLES / "topology.json").read_text(encoding="utf-8")))
        for zone in ("a", "b"):
            self.add("dc-" + zone, None, "datacenter", "ЦОД " + zone.upper())
            self.add("rack-" + zone, "dc-" + zone, "rack", "Стойка " + zone.upper())
            self.add("host-" + zone, "rack-" + zone, "server", "Сервер " + zone.upper())
        for source, vm in SOURCE_VMS.items():
            host = "host-b" if source == "agent-b" else "host-a"
            self.add(vm, host, "vm", "VM " + vm[3:].upper(), source)
        for service in self.topology.services:
            source = self.objects[service.host_id].source_id
            self.add(service.id, service.host_id, "container", service.name, source)
        for slug, name in (("api", "Сценарий CPU"), ("empty", "Без замеров"), ("stopped", "Остановлен"),
                           ("stale", "Источник молчит")):
            self.add("vm-sim." + slug, "vm-sim", "container", name, "sim")
        now = now.replace(microsecond=0)
        for obj, seconds_ago, state, cpu, memory in (
            ("vm-a.web-check", 20, "running", 0, 1048576),
            ("vm-a.web-check", 10, "running", None, 1048576),
            ("vm-a.web-check", 0, "running", 22, 2097152),
            ("vm-b.echo", 0, "running", 91, 4194304),
            ("vm-sim.stopped", 0, "stopped", None, None),
            ("vm-sim.stale", 60, "running", 13, 1048576),
        ):
            self.append(self.objects[obj].source_id, Sample(
                object_id=obj, observed_at=now - timedelta(seconds=seconds_ago),
                runtime_state=state, cpu_pct=cpu, memory_used_bytes=memory))

    def add(self, key, parent, kind, name, source=None):
        obj = InfraObject(id=key, parent_id=parent, kind=kind, name=name, source_id=source)
        self.objects[key] = obj
        return obj

    def measured_object(self, key):
        if key not in self.objects:
            raise ApiError(404, "object_unknown", "Объект отсутствует в каталоге")
        obj = self.objects[key]
        if obj.kind not in ("vm", "container"):
            raise ApiError(422, "not_measurable", "Замеры доступны для ВМ и контейнера")
        return obj

    def append(self, source_id, sample):
        self.series.setdefault(sample.object_id, {})[sample.observed_at] = sample
        self.events.append(Event(sequence=len(self.events) + 1, source_id=source_id, sample=sample))

    def ingest(self, batch: Batch, now):
        key = (batch.source_id, batch.batch_id)
        previous = self.batches.get(key)
        if previous is not None:
            if previous != batch:
                raise ApiError(409, "batch_conflict", "Этот batch_id уже использован с другим содержимым")
            return Receipt(batch_id=batch.batch_id, result="duplicate", inserted_samples=0)
        seen = set()
        for sample in batch.samples:
            if sample.observed_at > now + timedelta(seconds=60):
                raise ApiError(422, "clock_ahead", "Часы источника опережают сервер более чем на 60 секунд")
            obj = self.measured_object(sample.object_id)
            if obj.source_id != batch.source_id:
                raise ApiError(403, "object_forbidden", "Объект принадлежит другому источнику")
            point = (sample.object_id, sample.observed_at)
            if point in seen or sample.observed_at in self.series.get(sample.object_id, {}):
                raise ApiError(409, "sample_conflict", "Для объекта уже есть замер с таким временем")
            seen.add(point)
        for sample in batch.samples:
            self.append(batch.source_id, sample)
        self.batches[key] = batch
        return Receipt(batch_id=batch.batch_id, result="accepted", inserted_samples=len(seen))

    def latest(self, key, now):
        obj = self.measured_object(key)
        series = self.series.get(key, {})
        last = series[max(series)] if series else None
        status = "no_data"
        if last and now - last.observed_at <= timedelta(seconds=2 * self.intervals[obj.source_id]):
            if last.runtime_state == "stopped":
                status = "stopped"
            elif last.cpu_pct is not None and last.cpu_pct >= 85:
                status = "high_cpu"
            elif last.cpu_pct is not None or last.memory_used_bytes is not None:
                status = "ok"
        return Latest(object_id=key, interval_seconds=self.intervals[obj.source_id], status=status, sample=last)

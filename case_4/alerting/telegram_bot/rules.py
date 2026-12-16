"""Pure transitions for the v1 CPU rule."""
from dataclasses import dataclass
from datetime import datetime, timezone

from contracts.v1.models import Event

CPU_THRESHOLD = 85
RULE_ID = "cpu-high"
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def observed_microseconds(value: datetime) -> int:
    delta = value - EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


@dataclass(frozen=True)
class Transition:
    opening_sequence: int
    opened: bool


def cpu_transition(event: Event, opening_sequence: int | None) -> Transition | None:
    sample = event.sample
    if sample.runtime_state == "stopped" or sample.cpu_pct is None:
        return None
    if sample.cpu_pct >= CPU_THRESHOLD:
        return Transition(event.sequence, True) if opening_sequence is None else None
    return Transition(opening_sequence, False) if opening_sequence is not None else None


def incident_text(event: Event, change: Transition) -> tuple[str, str]:
    sample = event.sample
    identity = f"{RULE_ID}:{sample.object_id}:{change.opening_sequence}"
    title = "🟠 Высокий CPU" if change.opened else "🟢 CPU в норме"
    lines = [f"{title} · {sample.object_id}", f"CPU: {sample.cpu_pct:g}%"]
    if change.opened:
        lines[-1] += f" · порог {CPU_THRESHOLD}%"
    if sample.memory_used_bytes is not None:
        lines.append(f"Память: {sample.memory_used_bytes:,} байт".replace(",", " "))
    stamp = sample.observed_at.isoformat(timespec="microseconds").replace("+00:00", "Z")
    lines.extend((f"Время: {stamp}", f"Источник: {event.source_id}", f"Инцидент: {identity}"))
    return identity, "\n".join(lines)

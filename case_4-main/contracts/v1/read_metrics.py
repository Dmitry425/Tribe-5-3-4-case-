from datetime import datetime, timedelta

from contracts.v1.models import Latest, Sample


def build_latest(object_id: str, interval_seconds: int, sample: Sample | None, now: datetime) -> Latest:
    status = "no_data"
    if sample is not None and now - sample.observed_at <= timedelta(seconds=2 * interval_seconds):
        if sample.runtime_state == "stopped":
            status = "stopped"
        elif sample.cpu_pct is not None and sample.cpu_pct >= 85:
            status = "high_cpu"
        elif sample.cpu_pct is not None or sample.memory_used_bytes is not None:
            status = "ok"
    return Latest(object_id=object_id, interval_seconds=interval_seconds, status=status, sample=sample)


def valid_history_window(start: datetime, end: datetime) -> bool:
    return timedelta(0) < end - start <= timedelta(days=31)

"""Replay a repeatable scenario through the actual HTTP ingest interface."""

import argparse
import os
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from tools.api_client import request


# Zero, first incident, repeat, recovery, missing CPU, stop, second incident, recovery.
STEPS = [("running", 0), ("running", 91), ("running", 96), ("running", 30),
         ("running", None), ("stopped", None), ("running", 92), ("running", 18)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--live", action="store_true", help="Ждать один интервал источника между замерами")
    args = parser.parse_args()
    token = os.getenv("ZUNAMI_SIM_TOKEN", "demo-sim")
    path = "sources/sim/settings"
    interval = request(args.url, path, token)["interval_seconds"]
    end = datetime.now(timezone.utc)
    spacing = timedelta(seconds=interval)
    origin = end - spacing * (len(STEPS) - 1)
    if not args.live:
        last = request(args.url, "objects/vm-sim.api/latest")["sample"]
        if last:
            previous = datetime.fromisoformat(last["observed_at"].replace("Z", "+00:00"))
            if previous >= origin:
                origin = previous + timedelta(microseconds=1)
                spacing = max(timedelta(microseconds=1), (end - origin) // (len(STEPS) - 1))
    for index, (state, cpu) in enumerate(STEPS):
        if args.live and index:
            time.sleep(request(args.url, path, token)["interval_seconds"])
        stamp = datetime.now(timezone.utc) if args.live else origin + spacing * index
        sample = {"object_id": "vm-sim.api", "observed_at": stamp.isoformat(), "runtime_state": state,
                  "cpu_pct": cpu, "memory_used_bytes": 67108864 if state == "running" else None}
        body = {"source_id": "sim", "batch_id": str(uuid4()), "samples": [sample]}
        result = request(args.url, "metrics/batches", token, body)
        print(stamp.isoformat(), state, cpu, result["result"], flush=True)


if __name__ == "__main__":
    main()

import argparse
import os
from datetime import datetime

from tools.api_client import request


def transitions(events, object_id):
    active = False
    last = None
    for event in events:
        sample = event["sample"]
        if sample["object_id"] != object_id:
            continue
        when = datetime.fromisoformat(sample["observed_at"].replace("Z", "+00:00"))
        if last is not None and when <= last:
            continue
        last = when
        value = sample["cpu_pct"]
        if sample["runtime_state"] == "stopped" or value is None:
            continue
        high = value >= 85
        if active != high:
            active = high
            yield ("OPEN" if high else "RECOVERED"), sample


def pages(url, token):
    cursor = 0
    while True:
        page = request(url, f"events?after={cursor}&limit=100", token)
        if not page["items"]:
            return
        yield from page["items"]
        cursor = page["next_cursor"]


def main():
    parser = argparse.ArgumentParser(
        description="Read one object's event stream and print incident transitions for onboarding."
    )
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--object", default="vm-sim.api")
    args = parser.parse_args()
    token = os.getenv("ZUNAMI_WORKER_TOKEN", "demo-alerts")
    for action, sample in transitions(pages(args.url, token), args.object):
        print(action, sample["object_id"], sample["cpu_pct"], sample["observed_at"])


if __name__ == "__main__":
    main()

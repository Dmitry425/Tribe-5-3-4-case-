"""Black-box v1 acceptance on a team test stand with a registered sim source."""

import argparse
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import uuid4

from tools.api_client import request


def check(ok, explanation):
    if not ok:
        raise SystemExit("FAIL: " + explanation)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    sim = os.getenv("ZUNAMI_SIM_TOKEN", "demo-sim")
    worker = os.getenv("ZUNAMI_WORKER_TOKEN", "demo-alerts")
    oid = "vm-sim.qa-" + uuid4().hex[:12]
    now = datetime.now(timezone.utc)
    entity = request(args.url, "sources/sim/containers/" + oid, sim, {"name": "Проверка v1"}, "PUT")
    check(entity["parent_id"] == "vm-sim", "Неверный родитель контейнера")
    ids = [obj["id"] for obj in request(args.url, "objects")["items"]]
    check(oid in ids, "Контейнер отсутствует в дереве")
    batch = {"batch_id": str(uuid4()), "source_id": "sim", "samples": [
        {"object_id": oid, "observed_at": (now - timedelta(seconds=1-i)).isoformat(), "runtime_state": "running",
         "cpu_pct": v, "memory_used_bytes": 4096} for i, v in enumerate([0, 90])
    ]}
    for result, count in (("accepted", 2), ("duplicate", 0)):
        receipt = request(args.url, "metrics/batches", sim, batch)
        check((receipt["result"], receipt["inserted_samples"]) == (result, count), "Ошибка повтора пакета")
    latest = request(args.url, f"objects/{oid}/latest")
    check(latest["status"] == "high_cpu" and latest["sample"]["cpu_pct"] == 90, "Ошибка карточки")
    params = {"start": (now - timedelta(seconds=2)).isoformat(), "end": (now + timedelta(seconds=1)).isoformat()}
    history = request(args.url, f"objects/{oid}/history?" + urlencode(params))
    check([p["cpu_pct"] for p in history["items"]] == [0, 90], "Неверная история")
    cursor = 0
    readings = []
    # A test stand may already contain events from other sources.
    while True:
        page = request(args.url, f"events?after={cursor}&limit=500", worker)
        readings.extend(e["sample"]["cpu_pct"] for e in page["items"] if e["sample"]["object_id"] == oid)
        if len(readings) >= 2 or not page["items"]:
            break
        check(page["next_cursor"] > cursor, "Курсор застрял")
        cursor = page["next_cursor"]
    check(readings == [0, 90], "Замеры не дошли до worker")
    print("PASS", oid, "tree | batch + retry | latest | history | events")


if __name__ == "__main__":
    main()

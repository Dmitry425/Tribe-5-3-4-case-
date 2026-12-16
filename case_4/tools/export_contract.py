import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from mock_api.app import create_app

CONTRACT = Path(__file__).resolve().parents[1] / "contracts" / "v1"


def artifacts():
    app = create_app(lambda: datetime(2025, 1, 1, 4, 1, tzinfo=timezone.utc))
    with TestClient(app) as api:
        def get(path, **kwargs):
            response = api.get("/api/v1/" + path, **kwargs)
            response.raise_for_status()
            return response.json()

        example = {"objects": get("objects")}
        for label, key in (("ok", "vm-a.web-check"), ("high_cpu", "vm-b.echo"),
                           ("stopped", "vm-sim.stopped"), ("stale", "vm-sim.stale"),
                           ("empty", "vm-sim.empty")):
            example[label] = get("objects/" + key + "/latest")
        example["history"] = get("objects/vm-a.web-check/history",
                                 params={"start": "2025-01-01T04:00:00Z", "end": "2025-01-01T04:02:00Z"})
        example["events"] = get("events", params={"after": 3, "limit": 2},
                                headers={"Authorization": "Bearer demo-alerts"})
        example["settings"] = get("sources/agent-a/settings", headers={"Authorization": "Bearer demo-a"})
        batch = json.loads((CONTRACT / "examples/batch.json").read_text(encoding="utf-8"))
        for name in ("accepted", "duplicate"):
            receipt = api.post("/api/v1/metrics/batches", json=batch, headers={"Authorization": "Bearer demo-sim"})
            receipt.raise_for_status()
            example[name] = receipt.json()
    return {"openapi.json": app.openapi(), "examples/responses.json": example}


def main():
    parser = argparse.ArgumentParser(
        description="Export the reviewable contract and deterministic example responses."
    )
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    for path, value in artifacts().items():
        destination = CONTRACT / path
        rendered = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
        if check:
            if not destination.exists() or destination.read_text(encoding="utf-8") != rendered:
                raise SystemExit(f"Обновите {path}: python -m tools.export_contract")
        else:
            destination.write_text(rendered, encoding="utf-8")
        print(path)


if __name__ == "__main__":
    main()

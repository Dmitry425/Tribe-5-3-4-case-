"""Run a synthetic benchmark or compare existing reports."""

import argparse
import asyncio
import json
import platform
import subprocess
from pathlib import Path

import httpx2
import psycopg
from pydantic import ValidationError

from .report import export, summarize
from .scenario import SIZES, Scenario, inventory
from .stand import ROOT, api, cluster, open_database
from .traffic import Measurement, measure, register


def database_bytes(db: psycopg.Connection) -> int:
    return db.execute("SELECT pg_database_size(current_database())").fetchone()[0]


def verify(
    db: psycopg.Connection, scenario: Scenario, result: Measurement, initial_bytes: int,
) -> dict:
    ids = [item.batch_id for item in result.attempts if not item.replay]
    # The warm-up uses the same objects and different UUIDs. Include timed-out
    # batches too, because a lost acknowledgement need not imply rollback.
    saved, events, head = db.execute(
        """
        WITH measured AS (
            SELECT source_id, object_id, observed_at
            FROM samples
            WHERE batch_id = ANY(%s::uuid[])
        )
        SELECT (SELECT count(*) FROM measured),
               (SELECT count(*) FROM measured
                JOIN metric_events USING (source_id, object_id, observed_at)),
               (SELECT last_sequence FROM feed_head WHERE id = 1)
        """,
        (ids,),
    ).fetchone()
    summary = summarize(scenario, result, saved, events)
    summary["reader_backlog_events"] = head - result.cursor if scenario.read_probes else None
    summary["database_growth_bytes"] = database_bytes(db) - initial_bytes
    summary["postgres"] = db.info.parameter_status("server_version")
    summary["python"] = platform.python_version()
    summary["platform"] = platform.platform()
    try:
        summary["base_commit"] = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        summary["base_commit"] = None
    return summary


def save_samples(db: psycopg.Connection, result: Measurement, output: Path) -> None:
    """Stream committed samples after measurement, excluding warm-up and retries."""
    ids = [item.batch_id for item in result.attempts if not item.replay]
    query = """
        COPY (
            SELECT source_id, object_id, observed_at AT TIME ZONE 'UTC' AS observed_at_utc,
                   batch_id, runtime_state, cpu_pct, memory_used_bytes
            FROM samples
            WHERE batch_id = ANY(%s::uuid[])
            ORDER BY observed_at, object_id
        ) TO STDOUT WITH (FORMAT CSV, HEADER TRUE)
    """
    path = output / "samples.csv"
    with db.cursor() as cursor, path.open("xb") as stream:
        with cursor.copy(query, (ids,)) as copy:
            for block in copy:
                stream.write(block)
    with (output / "README.md").open("a", encoding="utf-8") as report:
        report.write("\n[Измерения CPU и памяти из PostgreSQL](samples.csv)\n")


async def experiment(scenario: Scenario, output: Path, export_samples: bool) -> bool:
    objects = inventory(scenario)
    print("Starting isolated PostgreSQL and API...", flush=True)
    with cluster() as env, open_database(env) as db:
        with api(env) as url:
            tokens = {"agent-a": env["AGENT_A_TOKEN"], "agent-b": env["AGENT_B_TOKEN"]}
            worker = env["WORKER_TOKEN"]
            async with httpx2.AsyncClient(
                base_url=url, trust_env=False, timeout=scenario.timeout,
                limits=httpx2.Limits(max_connections=scenario.parallel + 2),
            ) as client:
                print(f"Registering {scenario.objects} synthetic objects...", flush=True)
                await register(client, scenario, objects, tokens, env["OPERATOR_TOKEN"])
                cursor = 0
                if scenario.warmup:
                    print(f"Warm-up: {scenario.warmup} cycles", flush=True)
                    warm = await measure(
                        client, scenario, objects, tokens, worker, scenario.warmup,
                    )
                    inserted = sum(item.inserted for item in warm.attempts)
                    if inserted != scenario.objects * scenario.warmup or any(
                        item.outcome not in ("accepted", "duplicate") for item in warm.attempts
                    ):
                        raise RuntimeError("Warm-up failed, measurement cancelled")
                    cursor = warm.cursor
                initial_bytes = database_bytes(db)
                print(f"Measuring {scenario.cycles} cycles...", flush=True)
                result = await measure(
                    client, scenario, objects, tokens, worker, scenario.cycles, cursor,
                )
        summary = verify(db, scenario, result, initial_bytes)
        export(output, [summary], result)
        if export_samples:
            save_samples(db, result, output)
    print(json.dumps(summary, indent=2))
    print(output.resolve())
    return summary["verified"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Create a disposable PostgreSQL cluster and API")
    run.add_argument("--objects", type=int, choices=SIZES, required=True)
    run.add_argument("--profile", choices=["normal", "critical"], default="normal")
    run.add_argument(
        "--interval", type=float, help="Seconds per cycle (normal 10, critical 1)",
    )
    run.add_argument("--cycles", type=int, default=6)
    run.add_argument("--warmup", type=int, default=0, help="Unmeasured cycles")
    run.add_argument("--batch-size", type=int, default=500)
    run.add_argument("--parallel", type=int, default=8, help="Concurrent POST limit")
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--timeout", type=float, default=30, help="HTTP timeout, seconds")
    run.add_argument("--repeat-every", type=int, default=0, help="Replay every Nth batch")
    run.add_argument("--read-probes", action="store_true", help="Read history and worker feed")
    run.add_argument(
        "--export-samples", action="store_true",
        help="Save measured PostgreSQL samples to samples.csv before cleanup",
    )
    run.add_argument("--output", type=Path, required=True, help="New directory for reports")
    compare = commands.add_parser("compare", help="Compare existing run directories offline")
    compare.add_argument("runs", type=Path, nargs="+")
    compare.add_argument("--output", type=Path, required=True)
    args = vars(parser.parse_args())
    output = args.pop("output")
    if output.exists():
        parser.error(f"Choose a new output directory: {output}")
    if args.pop("command") == "compare":
        rows = []
        for directory in args["runs"]:
            report = directory / "summary.json"
            row = json.loads(report.read_text(encoding="utf-8"))
            if not isinstance(row, dict) or row.get("synthetic") is not True:
                parser.error(f"Expected a single synthetic run: {report}")
            rows.append({"run": directory.name, **row})
        export(output, rows)
        print(output.resolve())
        return 0
    if args["interval"] is None:
        args["interval"] = 1 if args["profile"] == "critical" else 10
    export_samples = args.pop("export_samples")
    try:
        scenario = Scenario.model_validate(args)
    except ValidationError as exc:
        parser.error(str(exc))
    verified = asyncio.run(experiment(scenario, output, export_samples))
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(main())

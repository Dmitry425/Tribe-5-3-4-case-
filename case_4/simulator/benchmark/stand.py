"""Start only local, short-lived services. Never inherit a project database URL."""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx2
import psycopg


ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"
TOKEN_NAMES = (
    "AGENT_A_TOKEN", "AGENT_B_TOKEN", "AGENT_SIM_TOKEN",
    "WORKER_TOKEN", "OPERATOR_TOKEN",
)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def environment() -> dict[str, str]:
    # In particular PGHOSTADDR and PGSERVICE can override libpq routing.
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(("PG", "DB_", "UVICORN_", "ZUNAMI_"))
    }
    env.update(
        DB_HOST=HOST,
        DB_PORT=str(free_port()),
        DB_USER="zunami_bench",
        DB_NAME="zunami_bench",
        DB_PASSWORD=secrets.token_hex(32),
        PYTHON_DOTENV_DISABLED="1",
        CORS_ORIGINS="",
    )
    for name in TOKEN_NAMES:
        env[name] = secrets.token_hex(32)
    return env


@contextmanager
def cluster() -> Iterator[dict[str, str]]:
    """One initdb per experiment. pg_ctl gets an explicit data directory."""
    for program in ("initdb", "pg_ctl", "createdb", "postgres"):
        if not shutil.which(program):
            raise RuntimeError(f"Missing {program}. Add PostgreSQL 18 bin to PATH")
    env = environment()
    with TemporaryDirectory(prefix="zunami-bench-") as directory:
        root = Path(directory)
        data = root / "data"
        password = root / "password"
        password.write_text(env["DB_PASSWORD"] + "\n", encoding="ascii")
        subprocess.run(
            [
                "initdb", "-D", str(data), "-U", env["DB_USER"],
                "--encoding=UTF8", "--locale=C", "--auth=scram-sha-256",
                f"--pwfile={password}",
            ],
            env=env, check=True, stdout=subprocess.DEVNULL,
        )
        password.unlink()
        with (data / "postgresql.conf").open("a", encoding="ascii") as config:
            config.write(
                f"\nlisten_addresses = '{HOST}'\nport = {env['DB_PORT']}\n"
                "unix_socket_directories = ''\n"
            )
        control = ["pg_ctl", "-D", str(data), "-w"]
        log = root / "postgres.log"
        try:
            subprocess.run(
                [*control, "-l", str(log), "start"], check=True, env=env,
                stdout=subprocess.DEVNULL,
            )
            subprocess.run(
                ["createdb", "-h", HOST, "-p", env["DB_PORT"], "-U",
                 env["DB_USER"], "-w", env["DB_NAME"]],
                env={**env, "PGPASSWORD": env["DB_PASSWORD"]}, check=True,
            )
            for args in (["alembic", "upgrade", "head"], ["backend.seed"]):
                subprocess.run(
                    [sys.executable, "-m", *args], env=env, cwd=ROOT, check=True,
                )
            yield env
        finally:
            if (data / "postmaster.pid").exists():
                subprocess.run(
                    [*control, "-m", "fast", "stop"], check=True, env=env,
                    stdout=subprocess.DEVNULL,
                )


@contextmanager
def api(env: dict[str, str]) -> Iterator[str]:
    port = free_port()
    url = f"http://{HOST}:{port}"
    process = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "backend.main:app",
            "--host", HOST, "--port", str(port), "--workers", "1",
            "--no-access-log", "--log-level", "warning",
        ],
        cwd=ROOT, env=env,
    )
    try:
        deadline = time.monotonic() + 30
        with httpx2.Client(trust_env=False, timeout=1) as client:
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    if client.get(url + "/readyz").status_code == 200:
                        break
                except httpx2.RequestError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("Benchmark API failed to start")
        yield url
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def open_database(env: dict[str, str]) -> psycopg.Connection:
    # Explicit hostaddr also overrides any PGHOSTADDR in the parent process.
    return psycopg.connect(
        host=HOST, hostaddr=HOST, port=env["DB_PORT"], user="zunami_bench",
        password=env["DB_PASSWORD"], dbname="zunami_bench", autocommit=True,
        connect_timeout=3,
    )

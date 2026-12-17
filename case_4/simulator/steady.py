import argparse
import logging
import os
import signal
import threading
import time

from datetime import datetime, timezone
from pathlib import Path

from agent.api_client import APIClient
from agent.batch import build_batch
from agent.persistent_queue import PersistentQueue
from agent.settings import Settings, settings_loop
from agent.main import sender_loop


# Генерация синтетических метрик двух объектов.
def collect_samples(index):
    phase = index % 6
    stamp = datetime.now(timezone.utc).isoformat()

    return [
        {
            "object_id": "vm-sim",
            "observed_at": stamp,
            "runtime_state": "running",
            "cpu_pct": 20 + phase * 3,
            "memory_used_bytes": (512 + phase * 16) * 1024**2,
        },
        {
            "object_id": "vm-sim.api",
            "observed_at": stamp,
            "runtime_state": "running",
            "cpu_pct": 8 + phase * 2,
            "memory_used_bytes": (64 + phase * 4) * 1024**2,
        },
    ]



def scenario_samples(index, scenario):
    samples = collect_samples(index)

    if scenario == "normal" or index < 1:
        return "Норма", samples

    vm, container = samples

    if index < 2:
        vm["cpu_pct"] = 98
        vm["memory_used_bytes"] = 768 * 1024**2
        container["cpu_pct"] = 95
        container["memory_used_bytes"] = 256 * 1024**2

        return "Перегрузка CPU", samples

    if index < 3:
        vm["cpu_pct"] = 95
        container["runtime_state"] = "stopped"
        container["cpu_pct"] = None
        container["memory_used_bytes"] = None

        return "Остановка контейнера", samples

    if index < 5:
        return "Потеря замеров", []

    if index == 5:
        return "Восстановление", samples

    return "Норма", samples


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000"
    )
    parser.add_argument(
        "--scenario",
        choices=("normal", "incident"),
        default="normal"
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s"
    )

    token = os.environ["ZUNAMI_SIM_TOKEN"]

    # Отдельная постоянная очередь симулятора.
    queue = PersistentQueue(
        Path.home() / ".local/state/zunami-sim/queue.sqlite3"
    )

    if args.scenario == "incident" and queue.count():
        parser.error("Сначала разгрузите очередь в обычном режиме")

    settings = Settings()
    stop = threading.Event()
    ready = threading.Event()
    failed = threading.Event()

    # Корректная остановка процесса.
    def shutdown(signum, frame):
        stop.set()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    # Отдельные HTTP-клиенты для настроек и отправки.
    settings_client = APIClient(args.url, "sim", token)
    sender_client = APIClient(args.url, "sim", token)

    def guarded(target, *params):
        try:
            target(*params)
        except Exception:
            logging.error("Worker failed: %s", target.__name__)
            failed.set()
            stop.set()

    threads = [
        threading.Thread(
            target=guarded,
            args=(settings_loop, settings_client, settings, stop, ready)
        ),
        threading.Thread(
            target=guarded,
            args=(sender_loop, queue, sender_client, stop)
        ),
    ]

    for thread in threads:
        thread.start()

    try:
        while not stop.is_set() and not ready.wait(1):
            pass

        index = 0
        last_started = float("-inf")

        # Постоянный цикл генерации метрик.
        while not stop.is_set():
            now = time.monotonic()

            if now - last_started < settings.get_interval():
                stop.wait(1)
                continue

            last_started = now
            phase, samples = scenario_samples(index, args.scenario)

            logging.info("Сценарий: %s", phase)

            if samples:
                queue.enqueue(build_batch("sim", samples))

                logging.info(
                    "Collected %s simulated samples; queue: %s",
                    len(samples),
                    queue.count()
                )

            index += 1

    finally:
        stop.set()

        for thread in threads:
            thread.join()

        settings_client.close()
        sender_client.close()

        logging.info("Simulator stopped")

    if failed.is_set():
        raise SystemExit(1)


if __name__ == "__main__":
    main()

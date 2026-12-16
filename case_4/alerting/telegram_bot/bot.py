"""Run the Zunami worker and Telegram bot from the repository root."""
import argparse
from collections.abc import Callable
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading

from .demo import poll_demo_commands
from .feed import FeedClient, FeedError, poll_feed
from .presentation import MENU_MARKUP, MENU_TEXT
from .storage import Store
from .telegram import Telegram, TelegramError, send_outbox

CHAT_PATTERN = r"-?[1-9][0-9]*"


def environment(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Задай {name} в окружении.")
    return value


def valid_chat(name: str, value: str) -> str:
    if not re.fullmatch(CHAT_PATTERN, value):
        raise ValueError(f"{name} должен быть числовым ID чата.")
    return value


def serve(store: Store, telegram: Telegram, client: FeedClient | None) -> int:
    stop = threading.Event()
    failures: list[str] = []

    def supervise(name: str, action: Callable[[], None]) -> None:
        try:
            action()
            if not stop.is_set():
                raise RuntimeError("Задача остановилась без сигнала завершения.")
        except (FeedError, TelegramError) as error:
            logging.error("%s: %s", name, error)
            failures.append(name)
            stop.set()
        except Exception as error:
            # Do not log exception text or a trace which may contain a request URL.
            logging.error("Фоновая задача «%s» остановилась (%s). Состояние сохранено в SQLite.",
                          name, type(error).__name__)
            failures.append(name)
            stop.set()

    actions = {
        "Отправка Telegram": lambda: send_outbox(store, telegram, store.chat_id, stop),
        "Команды Telegram": lambda: poll_demo_commands(store, telegram, store.chat_id, stop, client),
    }
    if client is not None:
        actions["Лента v1"] = lambda: poll_feed(client, store, stop)
    workers = [threading.Thread(target=supervise, args=(name, action), name=name, daemon=True)
               for name, action in actions.items()]
    try:
        for thread in workers:
            thread.start()
        stop.wait()
    except KeyboardInterrupt:
        stop.set()
    finally:
        for thread in workers:
            if thread.ident is not None:
                thread.join(timeout=12)
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="читать командную ленту v1 и отправлять алерты")
    run.add_argument("--db", type=Path, help="явный путь SQLite, иначе ZUNAMI_ALERTING_DB")
    run.add_argument("--demo-only", action="store_true", help="только меню и синтетические сценарии")
    commands.add_parser("menu", help="отправить меню в основной Telegram-чат")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        telegram = Telegram(environment("TELEGRAM_BOT_TOKEN"))
        chat = valid_chat("TELEGRAM_CHAT_ID", environment("TELEGRAM_CHAT_ID"))
        if args.command == "menu":
            telegram.call("sendMessage", chat_id=chat, text=MENU_TEXT, reply_markup=MENU_MARKUP)
            return 0
        devops = os.environ.get("TELEGRAM_DEVOPS_CHAT_ID", "").strip()
        if devops:
            valid_chat("TELEGRAM_DEVOPS_CHAT_ID", devops)
        path = (args.db or Path(environment("ZUNAMI_ALERTING_DB"))).expanduser().resolve()
        client = None if args.demo_only else FeedClient(environment("ZUNAMI_API_URL"), environment("ZUNAMI_WORKER_TOKEN"))
        store = Store(path, chat, devops or None)
        logging.info("Воркер запущен. Начальный курсор %d. Режим: %s.", store.cursor(),
                     "демо" if args.demo_only else "лента v1")
        return serve(store, telegram, client)
    except sqlite3.Error:
        parser.exit(1, "Не удалось открыть или подготовить SQLite. Проверь путь и права записи.\n")
    except (ValueError, TelegramError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())

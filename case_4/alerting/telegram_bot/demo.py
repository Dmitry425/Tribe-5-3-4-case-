"""Interactive Telegram cards and explicitly synthetic diagnosis."""
import logging
import re
from threading import Event
import time

from contracts.v1.models import Latest

from .feed import FeedClient, FeedError
from .presentation import DEMO_BUTTON, HELP_BUTTON, LAST_BUTTON, SCENARIO_BUTTON
from .storage import Store
from .telegram import Telegram, TelegramError


def read_latest(client: FeedClient | None, name: str | None) -> Latest | None:
    if client and name:
        try:
            return client.latest(name)
        except FeedError as error:
            logging.warning("Карточка %s: %s", name, error)
    return None


def show_demo_diagnosis(store: Store, telegram: Telegram, chat_id: str, query: dict, incident: int, recovered: bool) -> None:
    if not store.demo_scenario_is_active(incident):
        telegram.call("answerCallbackQuery", callback_query_id=query["id"], text="Этот демо-сбой уже закрыт")
        return
    header = "🧪 Демо · диагностика\nКонтейнер: demo-container"
    cpu = max(93, store.thresholds["cpu"][0])
    memory = max(91, store.thresholds["memory"][0])
    problem = f"Найдена высокая нагрузка: CPU {cpu:g}%, память {memory:g}%."
    message = {"chat_id": chat_id, "message_id": query["message"]["message_id"],
               "reply_markup": {"inline_keyboard": []}}
    outcome = ("✅ Повторный замер: нагрузка в норме." if recovered else
               "⚠️ Повторный замер: нагрузка всё ещё высокая. Готовлю сводку для DevOps.")
    try:
        telegram.call("answerCallbackQuery", callback_query_id=query["id"])
        telegram.call("editMessageText", text=f"{header}\n\n1/3 · Проверяю последние метрики…", **message)
        time.sleep(1.2)
        telegram.call("editMessageText", text=f"{header}\n\n{problem}\n2/3 · Снимаю тестовую нагрузку…", **message)
        time.sleep(1.2)
        telegram.call("editMessageText", text=f"{header}\n\n{problem}\n3/3 · {outcome}", **message)
    finally:
        store.recover_demo_scenario(incident, recovered=recovered)


def handle_callback(store: Store, telegram: Telegram, chat_id: str, query: dict, update_id: int, client: FeedClient | None) -> None:
    message = query.get("message", {})
    if str(message.get("chat", {}).get("id")) != str(chat_id):
        return
    if query.get("data") == "demo:refresh":
        store.queue_demo(update_id, edit_message_id=message["message_id"])
        try:
            telegram.call("answerCallbackQuery", callback_query_id=query["id"])
        except TelegramError as error:
            print(f"Подтверждение обновления демо: {error}.", flush=True)
        return
    recovery = re.fullmatch(r"demo:(recover|fail):([0-9]{1,15})", query.get("data", ""))
    if recovery:
        try:
            show_demo_diagnosis(store, telegram, chat_id, query, int(recovery[2]), recovery[1] == "recover")
        except TelegramError as error:
            print(f"Демо-диагностика: {error}.", flush=True)
        return
    data = re.fullmatch(r"read:(page|container|demo):([0-9]{1,15})", query.get("data", ""))
    if not data:
        return
    try:
        telegram.call("answerCallbackQuery", callback_query_id=query["id"])
        number = int(data[2])
        latest = read_latest(client, store.reading_name(number)) if data[1] == "container" else None
        text, markup = store.reading_view(data[1], number, latest)
        telegram.call("editMessageText", chat_id=chat_id, message_id=message["message_id"],
                      text=text, reply_markup=markup)
    except TelegramError as error:
        print(f"Просмотр замера: {error}.", flush=True)


def poll_demo_commands(store: Store, telegram: Telegram, chat_id: str, stop: Event, client: FeedClient | None) -> None:
    offset = 0
    while not stop.is_set():
        try:
            updates = telegram.call("getUpdates", offset=offset, timeout=5,
                                    allowed_updates=["message", "callback_query"])
        except TelegramError as error:
            if error.code in (401, 403, 409):
                raise
            logging.warning("Приём команд: %s.", error)
            stop.wait(max(5, error.retry_after))
            continue
        if not isinstance(updates, list):
            logging.warning("Telegram вернул некорректный список команд.")
            stop.wait(5)
            continue
        for update in updates:
            update_id = update["update_id"]
            if "callback_query" in update:
                handle_callback(store, telegram, chat_id, update["callback_query"], update_id, client)
            message = update.get("message", {})
            text = message.get("text", "").strip()
            if str(message.get("chat", {}).get("id")) == str(chat_id):
                if text in ("/demo", DEMO_BUTTON):
                    store.queue_demo(update_id)
                elif text in ("/scenario", SCENARIO_BUTTON):
                    store.start_demo_scenario(update_id)
                elif text in ("/start", "/menu"):
                    store.queue_menu_reply(update_id, "menu")
                elif text == LAST_BUTTON:
                    store.queue_menu_reply(update_id, "last", read_latest(client, store.reading_name()))
                elif text == HELP_BUTTON:
                    store.queue_menu_reply(update_id, "help")
            offset = max(offset, update_id + 1)

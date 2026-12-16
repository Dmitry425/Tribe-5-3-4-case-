"""Telegram API and one outbox sender for alerts and demo cards."""
from http.client import HTTPException
import json
import logging
import re
from threading import Event
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .storage import Store

TOKEN_PATTERN = r"[0-9]+:[A-Za-z0-9_-]+"

class TelegramError(Exception):
    def __init__(self, code=0, retry_after=0, *, not_modified=False):
        self.not_modified = not_modified
        self.code = code
        self.retry_after = retry_after
        super().__init__(f"Telegram API: HTTP {code}" if code else "Telegram API недоступен")


class Telegram:
    def __init__(self, token: str):
        if not isinstance(token, str) or not re.fullmatch(TOKEN_PATTERN, token):
            raise ValueError("Токен Telegram имеет неверный формат.")
        self.base = f"https://api.telegram.org/bot{token}"

    def call(self, method: str, **data) -> object:
        request = Request(f"{self.base}/{method}", data=json.dumps(data).encode(),
                          headers={"Content-Type": "application/json"})
        http_status = 0
        try:
            with urlopen(request, timeout=8) as response:
                payload = json.load(response)
        except HTTPError as error:
            http_status = error.code
            with error:
                try:
                    payload = json.load(error)
                except (OSError, ValueError, HTTPException):
                    payload = {}
        except (URLError, OSError, ValueError, HTTPException):
            raise TelegramError() from None
        payload = payload if isinstance(payload, dict) else {}
        if payload.get("ok") is True and not http_status:
            return payload.get("result")
        parameters = payload.get("parameters")
        delay = parameters.get("retry_after") if isinstance(parameters, dict) else 0
        code = payload.get("error_code")
        description = payload.get("description")
        not_modified = isinstance(description, str) and "message is not modified" in description.lower()
        raise TelegramError(code if type(code) is int else http_status,
                            delay if type(delay) is int else 0, not_modified=not_modified)


def deliver_next(store: Store, telegram: Telegram, chat_id: str) -> bool:
    event = store.next_due(time.time())
    if event is None:
        return False

    label = event["incident_id"] or "-"
    message = {"chat_id": event["target_chat_id"] or chat_id, "text": event["text"]}
    if event["reply_markup"]:
        message["reply_markup"] = json.loads(event["reply_markup"])
    if event["parse_mode"]:
        message["parse_mode"] = event["parse_mode"]
    edit_id = event["edit_message_id"]
    try:
        if edit_id is None:
            result = telegram.call("sendMessage", **message)
        else:
            result = telegram.call("editMessageText", message_id=edit_id, **message)
        message_id = result.get("message_id") if isinstance(result, dict) else None
        if type(message_id) is not int or message_id <= 0:
            raise TelegramError()
    except TelegramError as error:
        if edit_id is not None and error.not_modified:
            store.update_delivery(event, "sent", message_id=edit_id)
        elif 400 <= error.code < 500 and error.code != 429:
            store.update_delivery(event, "failed", reason=str(error))
            logging.error("Доставка %d (%s): %s", event["id"], label, error)
        else:
            delay = min(60, 2 ** min(event["attempts"] + 1, 6))
            if error.code == 429 and error.retry_after > 0:
                delay = error.retry_after
            store.update_delivery(event, "pending", wait=delay, reason=str(error), rate_limit=error.code == 429)
            logging.warning("Доставка %d (%s): %s Повтор через %d с.", event["id"], label, error, delay)
    else:
        store.update_delivery(event, "sent", message_id=message_id)
        logging.info("Доставка %d (%s): отправлено, message_id=%d.", event["id"], label, message_id)
    return True


def send_outbox(store: Store, telegram: Telegram, chat_id: str, stop: Event) -> None:
    while not stop.is_set():
        if not deliver_next(store, telegram, chat_id):
            stop.wait(1)

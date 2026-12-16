"""Read the v1 feed and public latest endpoint with safe failure diagnostics."""
from http.client import HTTPException
import json
import logging
from threading import Event
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from pydantic import ValidationError

from contracts.v1.models import Feed, Latest

PAGE_SIZE = 100
POLL_INTERVAL = 2


class FeedError(Exception):
    def __init__(self, reason: str, *, retry: bool = False):
        super().__init__(reason)
        self.retry = retry


class FeedClient:
    def __init__(self, base: str, worker_token: str, timeout: float = 10):
        url = urlsplit(base)
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("ZUNAMI_API_URL должен быть базовым адресом HTTP(S) без учётных данных.")
        self.base = base.rstrip("/") + "/api/v1/"
        self.worker_token = worker_token
        self.timeout = timeout

    def read(self, path: str, *, worker: bool = False) -> object:
        req = Request(self.base + path, headers={"Accept": "application/json"})
        if worker:
            req.add_unredirected_header("Authorization", "Bearer " + self.worker_token)
        try:
            with urlopen(req, timeout=self.timeout) as response:
                return json.load(response)
        except HTTPError as error:
            status = error.code
            with error:
                try:
                    body = json.load(error)
                except (OSError, ValueError, HTTPException):
                    body = {}
            if status in (401, 403):
                raise FeedError(f"HTTP {status}: проверь токен worker и его роль.") from None
            if status == 409 and isinstance(body, dict) and body.get("code") == "cursor_ahead":
                raise FeedError("HTTP 409 cursor_ahead: проверь источник и SQLite. Курсор сохранён.") from None
            if status == 422:
                raise FeedError("HTTP 422: сервер отклонил параметры запроса v1.") from None
            raise FeedError(f"HTTP {status} от API v1.", retry=status >= 500 or status == 429) from None
        except (URLError, OSError, HTTPException):
            raise FeedError("API v1 недоступен или не ответил вовремя.", retry=True) from None
        except ValueError:
            raise FeedError("API v1 вернул повреждённый JSON.", retry=True) from None

    def page(self, after: int) -> Feed:
        payload = self.read("events?" + urlencode({"after": after, "limit": PAGE_SIZE}), worker=True)
        try:
            page = Feed.model_validate(payload)
        except ValidationError:
            raise FeedError("Страница событий не соответствует схеме v1.", retry=True) from None
        sequence = after
        for item in page.items:
            if item.sequence <= sequence:
                raise FeedError("События нарушают порядок исключительного курсора.", retry=True)
            sequence = item.sequence
        if len(page.items) > PAGE_SIZE or page.next_cursor != sequence:
            raise FeedError("Размер страницы или next_cursor нарушает контракт.", retry=True)
        return page

    def latest(self, object_id: str) -> Latest:
        payload = self.read(f"objects/{quote(object_id, safe='')}/latest")
        try:
            latest = Latest.model_validate(payload)
        except ValidationError:
            raise FeedError("Карточка latest не соответствует схеме v1.", retry=True) from None
        if latest.object_id != object_id or (latest.sample is not None and latest.sample.object_id != object_id):
            raise FeedError("Карточка latest относится к другому объекту.")
        return latest


class FeedStorage(Protocol):
    def cursor(self) -> int: ...
    def apply_page(self, after: int, page: Feed) -> int: ...


def poll_feed(client: FeedClient, store: FeedStorage, stop: Event) -> None:
    delay = POLL_INTERVAL
    while not stop.is_set():
        after = store.cursor()
        try:
            page = client.page(after)
        except FeedError as error:
            if not error.retry:
                raise
            logging.warning("Лента после %d: %s Повтор через %d с.", after, error, delay)
            stop.wait(delay)
            delay = min(60, delay * 2)
            continue
        count = store.apply_page(after, page)
        if page.items:
            logging.info("Лента: курсор %d → %d, событий %d, уведомлений %d.",
                         after, page.next_cursor, len(page.items), count)
        delay = POLL_INTERVAL
        if len(page.items) < PAGE_SIZE:
            stop.wait(POLL_INTERVAL)

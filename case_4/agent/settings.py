# Получение и хранение настроек интервала сбора.
# Опрос настроек работает независимо от сбора и отправки метрик.
import logging
import threading
import time

import requests


logger = logging.getLogger(__name__)


class Settings:

    def __init__(self, interval=1800):
        self.interval = interval  # Резервный интервал при старте: 30 минут.
        self.lock = threading.Lock()  # Блокировка общего значения интервала.

    def get_interval(self):
        # Сборщик читает значение под той же блокировкой, что и поток настроек.
        with self.lock:
            return self.interval

    def set_interval(self, interval):

        # Строго целое число: type(...) is int также исключает bool.
        if type(interval) is not int:
            raise ValueError("Interval must be an integer")

        # Допустимый диапазон интервала установлен контрактом API v1.
        if not 10 <= interval <= 3600:
            raise ValueError("Invalid interval")

        # Lock автоматически освобождается при выходе из with.
        with self.lock:
            old_interval = self.interval
            self.interval = interval

        # Не засоряем журнал сообщениями, если значение не менялось.
        if old_interval != interval:
            logger.info(
                "Interval changed: %s -> %s",
                old_interval,
                interval
            )


def refresh_settings(client, settings):

    try:
        response = client.get_settings()  # GET настроек своего источника.

        if not isinstance(response, dict):
            raise ValueError("Invalid settings response")

        # Убеждаемся, что ответ относится к нашему агенту.
        if response.get("source_id") != client.source_id:
            raise ValueError("Source ID mismatch")

        settings.set_interval(
            response.get("interval_seconds")
        )

        return True

    except (requests.RequestException, ValueError):
        # При недоступном API или неверном ответе не заменяем последнее
        # корректное значение интервала резервным или случайным значением.
        logger.warning(
            "Settings unavailable or invalid; keeping interval %s",
            settings.get_interval()
        )

        return False


def settings_loop(client, settings, stop, ready):
    # stop и ready — объекты threading.Event для координации потоков.
    while not stop.is_set():

        started = time.monotonic()  # Монотонный таймер для измерения длительности.

        try:
            refresh_settings(client, settings)
        finally:
            # Сигнализируем о завершении первой попытки, даже если API недоступен.
            ready.set()

        elapsed = time.monotonic() - started

        # Цель — запускать опрос раз в 10 секунд с учётом времени запроса.
        # Event.wait позволяет немедленно прервать ожидание при остановке.
        stop.wait(max(0, 10 - elapsed))

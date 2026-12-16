# Отправитель: одна попытка доставить самый старый пакет из очереди.
import logging

import requests


logger = logging.getLogger(__name__)


def send_once(queue, client):
    # Смотрим начало FIFO-очереди. Не удаляем пакет до квитанции API.
    item = queue.peek()

    if item is None:
        return "empty"  # Отправлять нечего.

    row_id, payload = item  # Распаковываем кортеж в две переменные.

    try:
        result = client.send_batch(payload)

    except requests.exceptions.HTTPError as error:
        # HTTPError означает, что сервер ответил ошибочным HTTP-статусом.
        status = error.response.status_code

        if status >= 500 or status == 429:
            # Временные ошибки сервера или ограничение частоты запросов.
            logger.warning(
                "Temporary API error: HTTP %s",
                status
            )
            return "retry"  # Пакет остаётся в очереди без изменений.

        # Прочие HTTP-ошибки требуют диагностики (например, 401, 403, 409, 422).
        # Повтор без устранения причины может навсегда блокировать FIFO.
        logger.error(
            "Batch blocked: HTTP %s",
            status
        )
        return "blocked"

    except requests.exceptions.RequestException:
        # Сетевая ошибка, тайм-аут и другие исключения requests.
        logger.warning("API connection failed")
        return "retry"

    except ValueError:
        # Клиент не смог подтвердить корректность ответа API.
        logger.error("Invalid API response")
        return "blocked"

    # APIClient уже проверил HTTP 200, batch_id и accepted/duplicate.
    # Только теперь можно удалить пакет из SQLite.
    queue.acknowledge(row_id)

    logger.info(
        "Batch %s: %s",
        result["batch_id"],
        result["result"]
    )

    return "sent"  # Успешная доставка; основной цикл возьмёт следующий пакет.

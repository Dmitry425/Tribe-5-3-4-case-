# HTTP-клиент рабочего API ZUNAMI. Здесь нет сбора системных метрик
# или удаления записей из очереди: модуль только взаимодействует с API.
import json

import requests


class APIClient:

    def __init__(self, api_url, source_id, token):
        # self хранит параметры конкретного экземпляра клиента.
        self.api_url = api_url.rstrip("/")  # Убираем лишний / на конце URL.
        self.source_id = source_id

        # Session хранит общие заголовки и повторно использует HTTP-соединения.
        self.session = requests.Session()

        # f-строка подставляет токен в заголовок. Сам секрет не выводим в журнал.
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        })

    def get_settings(self):
        # GET: получаем настройки только своего источника метрик.
        url = (
            f"{self.api_url}/api/v1/"
            f"sources/{self.source_id}/settings"
        )

        response = self.session.get(
            url,
            timeout=5,  # Ограничение ожидания сетевых операций.
            allow_redirects=False  # Не следуем за перенаправлениями.
        )

        response.raise_for_status()  # При HTTP 4xx/5xx создаёт HTTPError.

        if response.status_code != 200:
            raise ValueError("Unexpected settings response")

        return response.json()  # Декодируем JSON-ответ в объект Python.

    def register_container(self, object_id, name):
        # PUT: регистрируем контейнер или обновляем его имя с тем же object_id.
        url = (
            f"{self.api_url}/api/v1/sources/"
            f"{self.source_id}/containers/{object_id}"
        )

        response = self.session.put(
            url,
            json={"name": name},  # Тело запроса по схеме ContainerInput.
            timeout=5,
            allow_redirects=False
        )

        response.raise_for_status()

        if response.status_code != 200:
            raise ValueError("Unexpected registration response")

        return response.json()

    def send_batch(self, payload):
        # POST: отправляем сохранённый пакет метрик без пересоздания UUID.
        url = f"{self.api_url}/api/v1/metrics/batches"

        response = self.session.post(
            url,
            # Передаём исходную JSON-строку как UTF-8, не собирая пакет заново.
            data=payload.encode("utf-8"),
            timeout=5,
            allow_redirects=False
        )

        response.raise_for_status()

        if response.status_code != 200:
            raise ValueError("Unexpected batch response")

        result = response.json()

        # accepted — новый пакет принят, duplicate — уже был принят ранее.
        # Только эти результаты позволяют отправителю подтвердить доставку.
        if result.get("result") not in ("accepted", "duplicate"):
            raise ValueError("Unexpected batch result")

        # Проверяем, что квитанция относится именно к отправленному пакету.
        if result.get("batch_id") != json.loads(payload)["batch_id"]:
            raise ValueError("Batch ID mismatch")

        return result

    def close(self):
        self.session.close()  # Освобождаем сетевые ресурсы HTTP-сессии.

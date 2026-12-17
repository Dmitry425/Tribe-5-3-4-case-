# Главный модуль агента ZUNAMI.
# Объединяет сбор, постоянную очередь, доставку и опрос настроек.
import json
import logging
import re  # Regular Expressions — проверка формата идентификаторов.
import signal  # Обработка сигналов операционной системы.
import threading  # Потоки, блокировки и события.
import time

import docker
import requests

from agent.config import load_config
from agent.collector import collect_vm_metrics
from agent.docker_metrics import collect_container_metrics
from agent.batch import build_batch
from agent.persistent_queue import PersistentQueue
from agent.api_client import APIClient
from agent.sender import send_once
from agent.settings import Settings, settings_loop


logger = logging.getLogger(__name__)


class AgentDelivery:
    # Обёртка над APIClient: перед отправкой пакета регистрирует контейнеры.

    def __init__(self, client, config, stop):
        self.client = client
        self.config = config
        self.stop = stop
        self.registered = set() # Кеш уникальных ID зарегистрированных объектов.

    def register_objects(self, samples):

        for sample in samples:
            object_id = sample["object_id"]

            # ВМ уже создана в каталоге backend командой seed.
            if object_id == self.config.vm_id:
                continue

            # Агент может работать только с контейнерами своей ВМ.
            if not object_id.startswith(self.config.vm_id + "."):
                raise ValueError("Invalid container ownership")

            # Избегаем повторной регистрации при каждом сборе.
            if object_id in self.registered:
                continue

            # Не начинаем новый сетевой запрос при остановке программы.
            if self.stop.is_set():
                raise requests.ConnectionError("Agent stopping")

            result = self.client.register_container(
                object_id,
                object_id  # В текущей реализации имя совпадает с ID.
            )

            # Проверяем ID и родителя в ответе backend до добавления в кеш.
            if (
                result.get("id") != object_id
                or result.get("parent_id") != self.config.vm_id
            ):
                raise ValueError("Invalid registered object")

            self.registered.add(object_id)

            logger.info("Registered: %s", object_id)

    def send_batch(self, payload):

        # Читаем список замеров из исходного JSON. Сам payload не изменяем.
        samples = json.loads(payload)["samples"]

        self.register_objects(samples)

        try:
            return self.client.send_batch(payload)

        except requests.HTTPError as error:

            # Повторная регистрация предусмотрена только для object_unknown.
            if error.response.status_code != 404:
                raise  # Повторно выбрасываем исходное исключение.

            if error.response.json().get("code") != "object_unknown":
                raise

            # Каталог на сервере мог измениться. Сбрасываем локальный кеш,
            # регистрируем нужные контейнеры и повторяем тот же пакет один раз.
            self.registered.clear()

            self.register_objects(samples)

            return self.client.send_batch(payload)


def collect_samples(config):

    # Сначала замер всей ВМ через psutil, независимо от работы Docker.
    samples = [collect_vm_metrics(config.vm_id)]

    docker_client = None

    try:
        # Явно подключаемся к локальному Unix-сокету Docker на данной ВМ.
        docker_client = docker.DockerClient(
            base_url="unix:///var/run/docker.sock",
            timeout=5
        )

        containers = collect_container_metrics(docker_client)

        seen = set()  # ID контейнеров, уже включённых в текущий набор замеров.

        for sample in containers:
            object_id = sample["object_id"]

            # startswith проверяет принадлежность к данной ВМ.
            # fullmatch проверяет соответствие всей строки шаблону ObjectId API.
            if (
                not object_id.startswith(config.vm_id + ".")
                or not re.fullmatch(
                    r"[a-z0-9][a-z0-9._-]{0,95}",
                    object_id
                )
            ):
                logger.warning("Invalid object ID: %s", object_id)
                continue

            # Не добавляем второй контейнер с таким же ID в текущий набор.
            if object_id in seen:
                logger.warning("Duplicate object ID: %s", object_id)
                continue

            seen.add(object_id)
            samples.append(sample)

    except (docker.errors.DockerException, requests.RequestException):
        # Потеря связи с Docker не означает, что контейнеры остановлены.
        # Оставляем доступный замер ВМ; контейнерные метрики этого цикла
        # могут быть пропущены, вместо того чтобы подставлять выдуманные данные.
        logger.warning(
            "Docker unavailable; collecting VM metrics only"
        )

    finally:
        if docker_client is not None:
            docker_client.close()  # Освобождаем ресурсы Docker-клиента.

    return samples


def collector_loop(config, queue, settings, stop):
    # Сборщик не обращается к HTTP API и может работать при его отключении.
    last_started = None

    while not stop.is_set():

        now = time.monotonic()

        if last_started is not None:
            # Считаем оставшееся время с учётом актуального интервала.
            remaining = (
                settings.get_interval()
                - (now - last_started)
            )

            if remaining > 0:
                # Проверяем интервал не реже раза в секунду во время ожидания.
                # Так изменение 1800 -> 10 не заставляет ждать полчаса.
                stop.wait(min(1, remaining))
                continue

        last_started = now

        samples = collect_samples(config)

        # range с шагом 500 и срез списка обеспечивают лимит точек в пакете.
        for start in range(0, len(samples), 500):

            chunk = samples[start:start + 500]

            payload = build_batch(
                config.source_id,
                chunk
            )

            # Критически важно: сохраняем JSON на диске до любой отправки.
            queue.enqueue(payload)

        logger.info(
            "Collected %s samples; queue size: %s",
            len(samples),
            queue.count()
        )


def sender_loop(queue, client, stop):
    # Начальная задержка при временной ошибке — 2 секунды.
    delay = 2

    # Интервал повторных попыток при постоянной ошибке.
    blocked_delay = 60

    while not stop.is_set():

        result = send_once(queue, client)

        if result == "sent":
            # Пакет принят. Возвращаем начальную задержку.
            delay = 2

        elif result == "empty":
            # Очередь пуста. Не нагружаем процессор.
            delay = 2
            stop.wait(1)

        elif result == "retry":
            # Временная ошибка сети или сервера.
            stop.wait(delay)

            # Exponential backoff: увеличиваем задержку
            # до максимального значения 60 секунд.
            delay = min(delay * 2, 60)

        elif result == "blocked":
            # Постоянная ошибка требует диагностики.
            # Исходный пакет остаётся в SQLite.
            # UUID, время и порядок доставки сохраняются.

            logger.error(
                "Delivery blocked; retry in %s seconds; "
                "queue size: %s",
                blocked_delay,
                queue.count()
            )

            # Вместо бесконечного ожидания повторяем
            # попытку через установленный интервал.
            stop.wait(blocked_delay)

            delay = blocked_delay


def main():

    # Настраиваем единый формат журналов для запуска в терминале и через systemd.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s"
    )

    config = load_config()

    queue = PersistentQueue(config.queue_path)
    settings = Settings()

    # Event — общий флаг, который может проверяться несколькими потоками.
    stop = threading.Event()  # Запрос корректной остановки.
    ready = threading.Event()  # Первая попытка опроса настроек завершена.
    failed = threading.Event()  # Необработанная ошибка одного из циклов.

    def shutdown(signum, frame):
        # Обработчик системного сигнала не завершает работу мгновенно:
        # просит циклы остановиться и завершить свои операции.
        stop.set()

    signal.signal(signal.SIGTERM, shutdown)  # Остановка через systemd/timeout.
    signal.signal(signal.SIGINT, shutdown)  # Прерывание с клавиатуры Ctrl+C.

    # У каждого сетевого потока собственная HTTP-сессия.
    settings_client = APIClient(
        config.api_url,
        config.source_id,
        config.token
    )

    sender_client = APIClient(
        config.api_url,
        config.source_id,
        config.token
    )

    delivery = AgentDelivery(
        sender_client,
        config,
        stop
    )

    def guarded(target, *args):
        # *args собирает произвольное число аргументов для запуска функции.
        try:
            target(*args)

        except Exception:
            # Необработанная ошибка не должна незаметно убить один поток.
            # В текущей версии журналируем имя функции без деталей исключения.
            logger.error(
                "Worker failed: %s",
                target.__name__
            )
            failed.set()
            stop.set()

    # Два дополнительных потока: настройки и отправка.
    # Сбор метрик ниже выполняется в главном потоке Python.
    threads = [
        threading.Thread(
            target=guarded,
            args=(
                settings_loop,
                settings_client,
                settings,
                stop,
                ready
            ),
            name="settings"
        ),
        threading.Thread(
            target=guarded,
            args=(
                sender_loop,
                queue,
                delivery,
                stop
            ),
            name="sender"
        )
    ]

    logger.info("Agent started: %s", config.source_id)

    for thread in threads:
        thread.start()  # Начинаем параллельное выполнение функции потока.

    try:
        # Перед первым сбором ждём первой попытки получить настройки.
        # При неудаче используем начальное резервное значение.
        while not stop.is_set() and not ready.wait(1):
            pass

        guarded(
            collector_loop,
            config,
            queue,
            settings,
            stop
        )

    finally:
        # finally выполняется и при обычной остановке, и при исключении.
        stop.set()

        for thread in threads:
            thread.join()  # Дожидаемся завершения потока.

        settings_client.close()
        sender_client.close()

        logger.info("Agent stopped")

    if failed.is_set():
        raise SystemExit(1)  # Ненулевой код сообщает ОС об аварийном завершении.


# При запуске python -m agent.main вызывается main(),
# при импорте этого модуля агент автоматически не стартует.
if __name__ == "__main__":
    main()

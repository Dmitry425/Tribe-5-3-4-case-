# Модуль сбора CPU, RAM и состояния отдельных Docker-контейнеров.
from datetime import datetime, timezone

import docker  # Docker SDK: Python-клиент для Docker Engine API.


def calculate_cpu(stats):
    # Docker предоставляет накопительные счётчики CPU, а не готовый
    # процент относительно всей ВМ. Сравниваем два последовательных замера.
    try:
        current = stats["cpu_stats"]
        previous = stats["precpu_stats"]

        # Сколько процессорного времени использовал контейнер за интервал.
        cpu_delta = (
            current["cpu_usage"]["total_usage"]
            - previous["cpu_usage"]["total_usage"]
        )

        # Изменение суммарного счётчика CPU системы за тот же интервал.
        system_delta = (
            current["system_cpu_usage"]
            - previous["system_cpu_usage"]
        )

        # Если предыдущего корректного замера нет, процент неизвестен.
        if previous["system_cpu_usage"] <= 0:
            return None

        # Проверяем знаменатель и допустимый диапазон числителя.
        # Не умножаем на число CPU: контракт требует долю всей ВМ.
        if system_delta > 0 and 0 <= cpu_delta <= system_delta:
            return round(cpu_delta / system_delta * 100, 2)

    # Отсутствие нужного ключа или несовместимый тип данных:
    # возвращаем неизвестное значение, а не выдуманный ноль.
    except (KeyError, TypeError):
        pass

    return None  # При сериализации в JSON превращается в null.


def calculate_memory(stats):
    # get() позволяет получить ключ с запасным значением, если его нет.
    memory = stats.get("memory_stats", {})
    usage = memory.get("usage")

    if usage is None:
        return None  # Docker не предоставил данные о памяти.

    # Имена счётчиков неактивного файлового кеша зависят от версии cgroups.
    # Вычитаем кеш для приближённого расчёта working set контейнера.
    cache = memory.get("stats", {})
    inactive = cache.get(
        "total_inactive_file",
        cache.get("inactive_file", 0)
    )

    return max(0, usage - inactive)  # Защита от отрицательного результата.


def collect_container_metrics(client):
    samples = []  # Список замеров обнаруженных наблюдаемых контейнеров.

    # all=True включает остановленные контейнеры, что необходимо по контракту.
    for container in client.containers.list(all=True):
        # Устойчивый ID берём из специальной метки, а не из Docker hash.
        object_id = container.labels.get("io.zunami.object-id")

        if not object_id:
            continue  # Контейнер без метки не входит в наш мониторинг.

        container.reload()  # Обновляем сведения о состоянии через Docker API.

        if container.attrs["State"]["Running"]:
            # stream=False запрашивает конечный снимок статистики, а не поток.
            stats = container.stats(stream=False)
            state = "running"
            cpu = calculate_cpu(stats)
            memory = calculate_memory(stats)
        else:
            # Контракт: остановленный контейнер имеет две отсутствующие метрики.
            state = "stopped"
            cpu = None
            memory = None

        # Добавляем замер в список, не отправляя его в API из этого модуля.
        samples.append({
            "object_id": object_id,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "runtime_state": state,
            "cpu_pct": cpu,
            "memory_used_bytes": memory,
        })

    return samples


# Самостоятельная проверка подключения к локальному Docker Engine.
if __name__ == "__main__":
    client = docker.from_env()
    print(collect_container_metrics(client))

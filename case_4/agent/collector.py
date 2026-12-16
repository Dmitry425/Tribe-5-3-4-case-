# Модуль сбора метрик всей виртуальной машины (а не отдельного контейнера).
from datetime import datetime, timezone

import psutil  # Библиотека для получения системных показателей ОС.


def collect_vm_metrics(vm_id):
    # Измеряем загрузку всех логических CPU за одну секунду.
    # psutil возвращает процент от суммарной вычислительной мощности ВМ.
    cpu = psutil.cpu_percent(interval=1)
    memory = psutil.virtual_memory()

    # Формируем одну точку измерения по контракту API v1.
    return {
        "object_id": vm_id,  # Постоянный ID наблюдаемой ВМ.
        "observed_at": datetime.now(timezone.utc).isoformat(),  # Время замера в UTC.
        "runtime_state": "running",  # Агент выполняется на работающей ВМ.
        "cpu_pct": cpu,  # Процент загрузки всей ВМ, от 0 до 100.
        "memory_used_bytes": memory.total - memory.available,  # Используемая RAM в байтах.
    }


# Этот блок запускается только при непосредственном запуске модуля,
# но не при импорте collect_vm_metrics из другого файла.
if __name__ == "__main__":
    print(collect_vm_metrics("vm-b"))  # Диагностический запуск; ничего не отправляет в API.

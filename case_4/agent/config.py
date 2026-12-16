# Конфигурация: один и тот же исходный код работает на VM A и VM B,
# а различия между агентами передаются через переменные окружения.
import os

from dataclasses import dataclass, field
from pathlib import Path


# dataclass автоматически создаёт конструктор и другие служебные методы.
# frozen=True запрещает менять поля конфигурации после создания объекта.
@dataclass(frozen=True)
class Config:
    api_url: str  # Базовый URL API, без /api/v1.
    source_id: str  # Идентификатор источника метрик.
    vm_id: str  # Идентификатор ВМ в каталоге backend.
    token: str = field(repr=False)  # Не включаем секрет в repr объекта.
    queue_path: Path  # Путь к локальной SQLite-очереди.


def load_config():
    # os.environ — словарь переменных окружения процесса.
    # Обращение по ключу требует, чтобы переменная была задана.
    config = Config(
        api_url=os.environ["API_URL"].rstrip("/"),
        source_id=os.environ["SOURCE_ID"],
        vm_id=os.environ["VM_ID"],
        token=os.environ["AGENT_TOKEN"],
        queue_path=Path(os.environ["QUEUE_PATH"]).expanduser(),  # Разворачивает ~ в путь home.
    )

    # Проверяем допустимые пары source_id / vm_id для двух ВМ нашего стенда.
    if (config.source_id, config.vm_id) not in (
        ("agent-a", "vm-a"),
        ("agent-b", "vm-b"),
    ):
        raise ValueError("Invalid source and VM combination")

    # Токен должен быть непустым и не содержать пробельных символов.
    # any() возвращает True, если хотя бы один символ удовлетворяет условию.
    if not config.token or any(
        char.isspace() for char in config.token
    ):
        raise ValueError("Invalid agent token")

    return config

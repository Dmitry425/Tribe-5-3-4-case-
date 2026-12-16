# Модуль формирования пакетов метрик в формате контракта API v1.
import json
from uuid import uuid4


def build_batch(source_id, samples):
    # Контракт допускает от 1 до 500 точек в одном пакете.
    if not 1 <= len(samples) <= 500:
        raise ValueError("Batch must contain 1-500 samples")

    # UUID создаётся один раз при формировании нового пакета.
    # При повторной отправке нужно использовать уже сохранённое тело,
    # а не вызывать build_batch повторно для тех же замеров.
    batch = {
        "batch_id": str(uuid4()),  # UUID преобразуем в строку для JSON.
        "source_id": source_id,  # ID источника (agent-a или agent-b).
        "samples": samples,  # Список словарей метрик в исходном порядке.
    }

    # dumps сериализует Python-словарь в JSON-строку.
    # None становится null; запрещаем NaN и Infinity как невалидные JSON-числа.
    return json.dumps(
        batch,
        ensure_ascii=False,
        allow_nan=False
    )

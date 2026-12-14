
from yaml import safe_load
from pathlib import Path
import json
import csv
from netdoc.models import Network


def validate_root(data, file_format):
    if not isinstance(data, dict):
        raise ValueError(
            f"Некорректная структура {file_format}: "
            "корневой элемент должен быть объектом"
        )


def load_yaml(file_path):
    with open(file_path, encoding="utf-8") as f:
        data = safe_load(f)

    validate_root(data, "YAML")
    return Network(**data)


def load_json(file_path):
    with open(file_path, encoding="utf-8") as f:
        data = json.load(f)

    validate_root(data, "JSON")
    return Network(**data)


def validate_csv_file(file_path, expected_headers):
    with open(file_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)

        if reader.fieldnames != expected_headers:
            raise ValueError(
                f"Некорректные заголовки в {file_path.name}. "
                f"Ожидаются: {', '.join(expected_headers)}"
            )

        rows = []

        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(
                    f"Лишние столбцы в {file_path.name}, "
                    f"строка {row_number}"
                )

            if any(value is None for value in row.values()):
                raise ValueError(
                    f"Недостаточно столбцов в {file_path.name}, "
                    f"строка {row_number}"
                )

            rows.append(row)

        if not rows:
            raise ValueError(
                f"Файл {file_path.name} не содержит данных"
            )

        return rows


def load_csv(directory):
    directory = Path(directory)

    required_files = [
        "hosts.csv",
        "services.csv",
        "links.csv"
    ]

    missing_files = [
        file_name
        for file_name in required_files
        if not (directory / file_name).is_file()
    ]

    if missing_files:
        raise ValueError(
            f"Отсутствуют обязательные CSV-файлы: "
            f"{', '.join(missing_files)}"
        )

    hosts = validate_csv_file(
        directory / "hosts.csv",
        ["id", "name", "ip"]
    )

    services = validate_csv_file(
        directory / "services.csv",
        ["id", "name", "host_id", "criticality"]
    )

    links = validate_csv_file(
        directory / "links.csv",
        ["from_service_id", "to_service_id", "protocol", "port"]
    )

    return Network(
        schema_version="1.0",
        hosts=hosts,
        services=services,
        links=links
    )

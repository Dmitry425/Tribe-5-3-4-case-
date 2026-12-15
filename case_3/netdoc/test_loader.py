
import pytest
import csv

from pathlib import Path
from netdoc.loader import load_yaml, load_json, load_csv
from netdoc.models import Network


project_root = Path(__file__).parent.parent


def test_load_yaml():
    data = load_yaml(project_root / "network.yaml")

    assert isinstance(data, Network)
    assert len(data.hosts) == 2
    assert len(data.services) == 2
    assert len(data.links) == 1


def test_load_json():
    data = load_json(project_root / "network.json")

    assert isinstance(data, Network)
    assert len(data.hosts) == 2
    assert len(data.services) == 2
    assert len(data.links) == 1


def test_load_csv():
    data = load_csv(project_root / "network_data")

    assert isinstance(data, Network)
    assert len(data.hosts) == 2
    assert len(data.services) == 2
    assert len(data.links) == 1


def create_csv_directory(tmp_path):
    files = {
        "hosts.csv": (
            "id,name,ip\n"
            "vm-a,VM A,192.0.2.10\n"
        ),
        "services.csv": (
            "id,name,host_id,criticality\n"
            "vm-a.web,Web,vm-a,medium\n"
        ),
        "links.csv": (
            "from_service_id,to_service_id,protocol,port\n"
            "vm-a.web,vm-a.web,tcp,8082\n"
        )
    }

    for file_name, content in files.items():
        (tmp_path / file_name).write_text(
            content,
            encoding="utf-8"
        )

    return tmp_path


def test_csv_wrong_headers(tmp_path):
    directory = create_csv_directory(tmp_path)

    (directory / "hosts.csv").write_text(
        "id,name,address\n"
        "vm-a,VM A,192.0.2.10\n",
        encoding="utf-8"
    )

    with pytest.raises(ValueError, match="Некорректные заголовки"):
        load_csv(directory)


def test_csv_extra_column(tmp_path):
    directory = create_csv_directory(tmp_path)

    (directory / "hosts.csv").write_text(
        "id,name,ip\n"
        "vm-a,VM A,192.0.2.10,extra\n",
        encoding="utf-8"
    )

    with pytest.raises(ValueError, match="Лишние столбцы"):
        load_csv(directory)


def test_csv_missing_column(tmp_path):
    directory = create_csv_directory(tmp_path)

    (directory / "hosts.csv").write_text(
        "id,name,ip\n"
        "vm-a,VM A\n",
        encoding="utf-8"
    )

    with pytest.raises(ValueError, match="Недостаточно столбцов"):
        load_csv(directory)


def test_csv_empty_file(tmp_path):
    directory = create_csv_directory(tmp_path)

    (directory / "hosts.csv").write_text(
        "id,name,ip\n",
        encoding="utf-8"
    )

    with pytest.raises(ValueError, match="не содержит данных"):
        load_csv(directory)

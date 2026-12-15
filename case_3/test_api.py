
import json
import pytest

from pathlib import Path
from fastapi.testclient import TestClient
from api import app, MAX_FILE_SIZE, MAX_BATCH_SIZE


client = TestClient(app)

project_root = Path(__file__).parent


def read_network_json():
    return (project_root / "network.json").read_text(encoding="utf-8")


def read_csv_files():
    directory = project_root / "network_data"

    return [
        (name, (directory / name).read_bytes(), "text/csv")
        for name in ["hosts.csv", "services.csv", "links.csv"]
    ]


def test_root():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "service": "ZUNAMI",
        "status": "running"
    }


def test_invalid_json():
    response = client.post(
        "/generate",
        files={"file": ("broken.json", "{invalid json", "application/json")}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Некорректный JSON-файл"


def test_invalid_yaml():
    response = client.post(
        "/generate",
        files={"file": ("broken.yaml", "hosts: [\n  - invalid", "application/yaml")}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Некорректный YAML-файл"


def test_invalid_network():
    data = {
        "schema_version": "1.0",
        "hosts": [{"id": "vm-a", "name": "VM A", "ip": "not-an-ip"}],
        "services": [],
        "links": []
    }

    response = client.post(
        "/generate",
        files={"file": ("invalid.json", json.dumps(data), "application/json")}
    )

    assert response.status_code == 422
    assert "detail" in response.json()
    assert "not-an-ip" not in response.text


def test_empty_file():
    response = client.post(
        "/generate",
        files={"file": ("empty.json", b"", "application/json")}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Загружен пустой файл"


def test_unsupported_profile():
    response = client.post(
        "/generate",
        files={
            "file": (
                "network.json",
                read_network_json(),
                "application/json"
            )
        },
        data={"profile": "unknown"}
    )

    assert response.status_code == 400


def test_successful_generation():
    response = client.post(
        "/generate",
        files={
            "file": (
                "network.json",
                read_network_json(),
                "application/json"
            )
        },
        data={"profile": "hosts"}
    )

    assert response.status_code == 200

    result = response.json()

    assert result["status"] == "success"
    assert result["profile"] == "hosts"
    assert "@startuml" in result["puml"]
    assert "@enduml" in result["puml"]


def test_json_too_large():
    response = client.post(
        "/generate",
        files={
            "file": (
                "large.json",
                b"x" * (MAX_FILE_SIZE + 1),
                "application/json"
            )
        }
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Файл слишком большой"


def test_csv_file_too_large():
    csv_files = read_csv_files()

    csv_files[0] = (
        "hosts.csv",
        b"x" * (MAX_FILE_SIZE + 1),
        "text/csv"
    )

    response = client.post(
        "/generate",
        files=[("file_list", item) for item in csv_files]
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Файл слишком большой"


def test_csv_batch_too_large():
    csv_files = [
        ("hosts.csv", b"a" * 4_000_000, "text/csv"),
        ("services.csv", b"b" * 4_000_000, "text/csv"),
        ("links.csv", b"c" * 3_000_000, "text/csv")
    ]

    response = client.post(
        "/generate",
        files=[("file_list", item) for item in csv_files]
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Общий размер CSV-пакета слишком большой"


def test_csv_too_few_files():
    csv_files = read_csv_files()[:2]

    response = client.post(
        "/generate",
        files=[("file_list", item) for item in csv_files]
    )

    assert response.status_code == 400


def test_csv_too_many_files():
    csv_files = read_csv_files()
    csv_files.append(("extra.csv", b"extra", "text/csv"))

    response = client.post(
        "/generate",
        files=[("file_list", item) for item in csv_files]
    )

    assert response.status_code == 400


def test_csv_wrong_names():
    csv_files = read_csv_files()

    csv_files[0] = (
        "wrong.csv",
        csv_files[0][1],
        "text/csv"
    )

    response = client.post(
        "/generate",
        files=[("file_list", item) for item in csv_files]
    )

    assert response.status_code == 400


def test_csv_duplicate_names():
    csv_files = read_csv_files()

    csv_files[1] = (
        "hosts.csv",
        csv_files[1][1],
        "text/csv"
    )

    response = client.post(
        "/generate",
        files=[("file_list", item) for item in csv_files]
    )

    assert response.status_code == 400


def test_successful_csv_generation():
    csv_files = read_csv_files()

    response = client.post(
        "/generate",
        files=[("file_list", item) for item in csv_files],
        data={"profile": "hosts"}
    )

    assert response.status_code == 200

    result = response.json()

    assert result["status"] == "success"
    assert result["profile"] == "hosts"
    assert "@startuml" in result["puml"]
    assert "@enduml" in result["puml"]
    

def test_missing_file():
    response = client.post("/generate")

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Необходимо загрузить файл JSON/YAML или набор CSV-файлов"
    )


def test_unsupported_extension():
    response = client.post(
        "/generate",
        files={"file": ("network.txt", "some data", "text/plain")}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Неподдерживаемый формат файла"


def test_successful_yaml_generation():
    content = (project_root / "network.yaml").read_text(encoding="utf-8")

    response = client.post(
        "/generate",
        files={"file": ("network.yaml", content, "application/yaml")},
        data={"profile": "hosts"}
    )

    assert response.status_code == 200
    assert response.json()["status"] == "success"


@pytest.mark.parametrize(
    "profile",
    ["hosts", "services", "criticality"]
)
def test_all_profiles(profile):
    response = client.post(
        "/generate",
        files={
            "file": (
                "network.json",
                read_network_json(),
                "application/json"
            )
        },
        data={"profile": profile}
    )

    assert response.status_code == 200
    result = response.json()

    assert result["status"] == "success"
    assert result["profile"] == profile
    assert "@startuml" in result["puml"]
    assert "@enduml" in result["puml"]


def test_openapi_schema():
    response = client.get("/openapi.json")

    assert response.status_code == 200

    schema = response.json()

    assert "/generate" in schema["paths"]
    assert "post" in schema["paths"]["/generate"]
    assert "/" in schema["paths"]
    assert "get" in schema["paths"]["/"]

def test_both_upload_types():
    response = client.post(
        "/generate",
        files=[
            ("file", ("network.json", read_network_json(), "application/json")),
            ("file_list", ("hosts.csv", b"id,name,ip", "text/csv")),
            ("file_list", ("services.csv", b"id,name,host_id,criticality", "text/csv")),
            ("file_list", ("links.csv", b"from_service_id,to_service_id,protocol,port", "text/csv"))
        ]
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Нельзя одновременно отправлять один файл и список CSV-файлов"
    )

def test_error_response_format():
    response = client.post("/generate")

    assert response.status_code == 400
    assert list(response.json().keys()) == ["detail"]


def test_validation_error_does_not_expose_input():
    data = {
        "schema_version": "1.0",
        "hosts": [
            {
                "id": "secret-host",
                "name": "Secret host",
                "ip": "not-an-ip"
            }
        ],
        "services": [],
        "links": []
    }

    response = client.post(
        "/generate",
        files={
            "file": (
                "invalid.json",
                json.dumps(data),
                "application/json"
            )
        }
    )

    assert response.status_code == 422
    assert "secret-host" not in response.text
    assert "not-an-ip" not in response.text
    assert "C:\\Users" not in response.text

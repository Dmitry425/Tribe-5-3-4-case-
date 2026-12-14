
from fastapi import FastAPI, UploadFile, File, HTTPException, Form
from pathlib import Path
from netdoc.loader import load_json, load_yaml, load_csv
from netdoc.generators import (
    network_to_puml,
    services_to_puml,
    criticality_to_puml
)
from typing import Annotated
from json import JSONDecodeError
from pydantic import WithJsonSchema, ValidationError
from yaml import YAMLError
import tempfile


BinaryUploadFile = Annotated[
    UploadFile,
    WithJsonSchema({"type": "string", "format": "binary"})
]


MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_BATCH_SIZE = 10 * 1024 * 1024
CHUNK_SIZE = 64 * 1024

REQUIRED_CSV_FILES = {
    "hosts.csv",
    "services.csv",
    "links.csv"
}

app = FastAPI()


@app.get("/")
def root():
    return {
        "service": "ZUNAMI",
        "status": "running"
    }


async def save_upload(uploaded_file, destination, remaining_size):
    total_size = 0

    with open(destination, "wb") as temp_file:
        while True:
            chunk = await uploaded_file.read(CHUNK_SIZE)

            if not chunk:
                break

            total_size += len(chunk)

            if total_size > MAX_FILE_SIZE:
                raise HTTPException(
                    status_code=400,
                    detail="Файл слишком большой"
                )

            if total_size > remaining_size:
                raise HTTPException(
                    status_code=400,
                    detail="Общий размер CSV-пакета слишком большой"
                )

            temp_file.write(chunk)

    if total_size == 0:
        raise HTTPException(
            status_code=400,
            detail="Загружен пустой файл"
        )

    return total_size


def generate_puml(network, profile):
    if profile == "hosts":
        return network_to_puml(network)

    if profile == "services":
        return services_to_puml(network)

    return criticality_to_puml(network)


@app.post("/generate")
async def generate(
    file: UploadFile = File(None),
    file_list: list[BinaryUploadFile] | None = File(None),
    profile: str = Form("hosts")
):
    if file is not None and file_list is not None:
        raise HTTPException(
            status_code=400,
            detail="Нельзя одновременно отправлять один файл и список CSV-файлов"
        )

    if file is None and file_list is None:
        raise HTTPException(
            status_code=400,
            detail="Необходимо загрузить файл JSON/YAML или набор CSV-файлов"
        )

    if profile not in ["hosts", "services", "criticality"]:
        raise HTTPException(
            status_code=400,
            detail="Неподдерживаемый профиль для генерации puml"
        )

    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_dir = Path(temp_dir)

            if file is not None:
                file_extension = Path(file.filename or "").suffix.lower()

                if file_extension not in [".json", ".yaml", ".yml"]:
                    raise HTTPException(
                        status_code=400,
                        detail="Неподдерживаемый формат файла"
                    )

                temp_file_path = temp_dir / f"upload{file_extension}"

                await save_upload(
                    file,
                    temp_file_path,
                    MAX_FILE_SIZE
                )

                if file_extension == ".json":
                    network = load_json(temp_file_path)
                else:
                    network = load_yaml(temp_file_path)

            else:
                if len(file_list) != 3:
                    raise HTTPException(
                        status_code=400,
                        detail="Необходимо загрузить ровно три CSV-файла"
                    )

                uploaded_names = [
                    uploaded_file.filename
                    for uploaded_file in file_list
                ]

                if (
                    len(set(uploaded_names)) != 3
                    or set(uploaded_names) != REQUIRED_CSV_FILES
                ):
                    raise HTTPException(
                        status_code=400,
                        detail="CSV-пакет должен содержать hosts.csv, services.csv и links.csv"
                    )

                total_size = 0

                for uploaded_file in file_list:
                    file_name = uploaded_file.filename
                    temp_file_path = temp_dir / file_name

                    remaining_size = MAX_BATCH_SIZE - total_size

                    file_size = await save_upload(
                        uploaded_file,
                        temp_file_path,
                        remaining_size
                    )

                    total_size += file_size

                network = load_csv(temp_dir)

            puml_text = generate_puml(network, profile)

        return {
            "status": "success",
            "profile": profile,
            "puml": puml_text
        }

    except HTTPException:
        raise

    except ValidationError as error:
        errors = error.errors(
            include_input=False,
            include_context=False
        )
        raise HTTPException(status_code=422, detail=errors)

    except JSONDecodeError:
        raise HTTPException(
            status_code=400,
            detail="Некорректный JSON-файл"
        )

    except YAMLError:
        raise HTTPException(
            status_code=400,
            detail="Некорректный YAML-файл"
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Внутренняя ошибка сервера"
        )

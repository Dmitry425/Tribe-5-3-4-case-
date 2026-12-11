from fastapi import FastAPI,UploadFile,File,HTTPException,Form
from pathlib import Path
from netdoc.loader import load_json,load_yaml,load_csv
from netdoc.generators import network_to_puml,services_to_puml,criticality_to_puml
from typing import Annotated
from pydantic import WithJsonSchema,ValidationError
import tempfile
from yaml import YAMLError

BinaryUploadFile = Annotated[
    UploadFile,
    WithJsonSchema({"type": "string", "format": "binary"})
]

MAX_FILE_SIZE = 5 * 1024 * 1024

app = FastAPI()
@app.get("/")

def root():
    return {
        "service" : "ZUNAMI",
        "status" : "running"
    }
    
@app.post("/generate")

async def generate(file : UploadFile = File(None),file_list: list[BinaryUploadFile] | None = File(None),profile : str = Form("hosts")):
    if file is not None and file_list is not None:
        raise HTTPException(status_code = 400 ,detail = "Нельзя одновременно отправлять один файл и список CSV-файлов")
    elif (file is None) and (file_list is None):
        raise HTTPException(status_code = 400 ,detail = "Необходимо загрузить файл JSON/YAML или набор CSV-файлов")
    profiles = ["hosts","services","criticality"]
    if profile not in profiles:
        raise HTTPException(status_code=400,detail = "Неподдерживаемый профиль для генерации puml")
    try:
        if file is not None:
            content = await file.read()
            if len(content) == 0:
                raise HTTPException(status_code = 400,detail = "Загружен пустой файл")
            if len(content) > MAX_FILE_SIZE:
                raise HTTPException(status_code = 400,detail = "Файл слишком большой")
            file_extension = Path(file.filename).suffix.lower()
            extensions = [".json",".yaml",".yml"]
            if file_extension  not in extensions:
                raise HTTPException(status_code=400,detail = "Неподдерживаемый формат файла")
            with tempfile.TemporaryDirectory() as temp_dir:
                temp_file_path = Path(temp_dir) / f"upload{file_extension}"
                with open(temp_file_path, "wb") as temp_file:
                    temp_file.write(content)
                if file_extension == ".json":
                    network = load_json(temp_file_path)
                elif file_extension == ".yaml" or file_extension == ".yml":
                    network = load_yaml(temp_file_path)
                if profile == "hosts":
                    puml_text = network_to_puml(network)
                elif profile == "services":
                    puml_text = services_to_puml(network)
                else:
                    puml_text = criticality_to_puml(network)
            return {"status" : "success",
                    "profile" : profile,
                    "puml" : puml_text
                    }
        else:
            with tempfile.TemporaryDirectory() as temp_dir:
                for uploaded_file in file_list:
                    content = await uploaded_file.read()
                    if len(content) == 0:
                        raise HTTPException(status_code = 400,detail = "Загружен пустой файл")
                    if len(content) > MAX_FILE_SIZE:
                        raise HTTPException(status_code = 400,detail = "Файл слишком большой")
                    file_name = uploaded_file.filename
                    temp_file_path = Path(temp_dir) / Path(file_name).name
                    if temp_file_path.exists():
                        raise HTTPException(status_code = 400,detail = "Файл с таким именем уже загружен")
                    with open(temp_file_path, "wb") as temp_file:
                        temp_file.write(content)
                network = load_csv(temp_dir)
                if profile == "hosts":
                    puml_text = network_to_puml(network)
                elif profile == "services":
                    puml_text = services_to_puml(network)
                else:
                    puml_text = criticality_to_puml(network)
            return {"status" : "success",
                    "profile" : profile,
                    "puml" : puml_text
                    }
    except HTTPException:
        raise

    except ValidationError as error:
        errors = error.errors(include_context=False)
        raise HTTPException(status_code=422, detail=errors)

    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    
    except YAMLError as error:
        raise HTTPException(status_code=400, detail=str(error))

    except Exception:
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")
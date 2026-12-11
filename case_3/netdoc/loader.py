from yaml import safe_load
from pathlib import Path
import json
import csv
from netdoc.models import Network

def load_yaml(file_path):
    with open(file_path, encoding = "utf-8") as f:
        data = safe_load(f)
    
    return Network(**data)

def load_json(file_path):
    with open(file_path, encoding = "utf-8") as f:
        data = json.load(f)
    
    return Network(**data)
    
def load_csv(directory):
    directory = Path(directory)
    
    required_files = ["hosts.csv", "services.csv", "links.csv"]

    missing_files = [file_name for file_name in required_files 
                    if not (directory / file_name).exists()]

    if missing_files:
        raise ValueError(f"Отсутствуют обязательные CSV-файлы: {', '.join(missing_files)}")
    
    with open(directory / "hosts.csv",encoding = "utf-8") as f:
        hosts = list(csv.DictReader(f))
    
    with open(directory / "services.csv",encoding = "utf-8") as f:
        services = list(csv.DictReader(f))
    
    with open(directory / "links.csv",encoding = "utf-8") as f:
        links = list(csv.DictReader(f))
    return Network(schema_version = "1.0",hosts = hosts,services = services,links = links)
    
    
    

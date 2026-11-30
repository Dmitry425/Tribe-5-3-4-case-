from yaml import safe_load
import json
import csv
from netdoc.models import Network

def load_yaml(file_path):
    with open(file_path, encoding="utf-8") as f:
        data = safe_load(f)
    
    return Network(**data)

def load_json(file_path):
    with open(file_path, encoding="utf-8") as f:
        data = json.load(f)
    
    return Network(**data)
    
def load_csv(file_path):
    pass
    
    
    

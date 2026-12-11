from netdoc.loader import load_yaml,load_json,load_csv
from pathlib import Path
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
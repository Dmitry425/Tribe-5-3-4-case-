from netdoc.loader import load_yaml,load_json,load_csv
from netdoc.models import Network

def test_load_yaml():
    data = load_yaml(r"C:\Users\SENOM-VEX\Desktop\netdoc\network.yaml")

    assert isinstance(data, Network)
    assert len(data.hosts) == 2
    assert len(data.services) == 2
    assert len(data.links) == 1

def test_load_json():
    data = load_json(r"C:\Users\SENOM-VEX\Desktop\netdoc\network.json")

    assert isinstance(data, Network)
    assert len(data.hosts) == 2
    assert len(data.services) == 2
    assert len(data.links) == 1

def test_load_csv():
    data = load_csv(r"C:\Users\SENOM-VEX\Desktop\netdoc\network_data")

    assert isinstance(data, Network)
    assert len(data.hosts) == 2
    assert len(data.services) == 2
    assert len(data.links) == 1
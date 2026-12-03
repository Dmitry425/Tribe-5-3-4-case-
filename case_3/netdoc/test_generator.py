from netdoc.generators import network_to_puml, services_to_puml,criticality_to_puml
from netdoc.loader import load_json


def test_gen():
    data = network_to_puml(load_json(r"C:\Users\SENOM-VEX\Desktop\netdoc\network.json"))
    
    assert isinstance(data, str)
    assert '@startuml' in data and '@enduml' in data
    assert "Проверка HTTP" in data
    assert "Учебный HTTP" in data
    assert "vm_a_web_check --> vm_b_echo" in data
    print(data)

def test_services_gen():
    data = services_to_puml(load_json(r"C:\Users\SENOM-VEX\Desktop\netdoc\network.json"))
    
    assert isinstance(data, str)
    assert '@startuml' in data and '@enduml' in data
    assert "Проверка HTTP" in data
    assert "Учебный HTTP" in data
    assert "vm_a_web_check --> vm_b_echo" in data
    assert "node" not in data
    print(data)

def test_criticality_gen():
    data = criticality_to_puml(load_json(r"C:\Users\SENOM-VEX\Desktop\netdoc\network.json"))

    assert isinstance(data, str)
    assert '@startuml' in data and '@enduml' in data

    assert 'low' in data
    assert 'medium' in data
    assert 'high' in data
    assert 'critical' in data

    assert "Проверка HTTP" in data
    assert "Учебный HTTP" in data

    assert "vm_a_web_check --> vm_b_echo" in data
    print(data)
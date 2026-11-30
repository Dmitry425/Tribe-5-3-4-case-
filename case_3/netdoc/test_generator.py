from netdoc.generators import network_to_puml
from netdoc.loader import load_json


def test_gen():
    data = network_to_puml(load_json(r"C:\Users\SENOM-VEX\Desktop\netdoc\network.json"))
    
    assert isinstance(data, str)
    assert '@startuml' in data and '@enduml' in data
    assert "Проверка HTTP" in data
    assert "Учебный HTTP" in data
    assert "vm_a_web_check --> vm_b_echo" in data
    print(data)
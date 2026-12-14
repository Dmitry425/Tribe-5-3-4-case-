from netdoc.generators import network_to_puml, services_to_puml,criticality_to_puml
from netdoc.loader import load_json
import pytest
from pathlib import Path

project_root = Path(__file__).parent.parent

def test_gen():
    data = network_to_puml(load_json(project_root / "network.json"))

    assert isinstance(data, str)
    assert '@startuml' in data and '@enduml' in data
    assert "РџСЂРѕРІРµСЂРєР° HTTP" in data
    assert "РЈС‡РµР±РЅС‹Р№ HTTP" in data
    assert "vm_a_web_check --> vm_b_echo" in data
    print(data)

def test_services_gen():
    data = services_to_puml(load_json(project_root / "network.json"))

    assert isinstance(data, str)
    assert '@startuml' in data and '@enduml' in data
    assert "РџСЂРѕРІРµСЂРєР° HTTP" in data
    assert "РЈС‡РµР±РЅС‹Р№ HTTP" in data
    assert "vm_a_web_check --> vm_b_echo" in data
    assert "node" not in data
    print(data)

def test_criticality_gen():
    data = criticality_to_puml(load_json(project_root / "network.json"))

    assert isinstance(data, str)
    assert '@startuml' in data and '@enduml' in data

    assert 'low' in data
    assert 'medium' in data
    assert 'high' in data
    assert 'critical' in data

    assert "РџСЂРѕРІРµСЂРєР° HTTP" in data
    assert "РЈС‡РµР±РЅС‹Р№ HTTP" in data

    assert "vm_a_web_check --> vm_b_echo" in data
    print(data)


def test_alias_collision():
    network = load_json(project_root / "network.json").model_copy(deep=True)

    network.services[0].id = "a-b"
    network.services[1].id = "a_b"

    network.links[0].from_service_id = "a-b"
    network.links[0].to_service_id = "a_b"

    generators = [
        network_to_puml,
        services_to_puml,
        criticality_to_puml
    ]

    for generator in generators:
        data = generator(network)

        assert 'as a_b' in data
        assert 'as a_b_2' in data
        assert 'a_b --> a_b_2 : tcp:8082' in data
        assert data.count('-->') == 1


def test_duplicate_host_names():
    network = load_json(project_root / "network.json").model_copy(deep=True)

    network.hosts[1].name = network.hosts[0].name

    data = network_to_puml(network)

    assert 'VM A (192.0.2.10)' in data
    assert 'VM A (192.0.2.11)' in data
    assert data.count('node "') == 2


def test_safe_labels():
    network = load_json(project_root / "network.json").model_copy(deep=True)

    network.services[0].name = 'Server\nEast "test" \\ backup'

    data = services_to_puml(network)

    assert 'Server East \\"test\\" \\\\ backup' in data
    assert data.count('\n') == data.count('\n')
    assert '@startuml' in data
    assert '@enduml' in data


def test_deterministic_generation():
    network = load_json(project_root / "network.json")

    first = network_to_puml(network)
    second = network_to_puml(network)

    assert first == second

def test_hosts_only_network():
    network = load_json(project_root / "network.json").model_copy(deep=True)
    network.services = []
    network.links = []

    data = network_to_puml(network)

    assert "node " in data
    assert "@startuml" in data
    assert "@enduml" in data


def test_services_profile_without_services():
    network = load_json(project_root / "network.json").model_copy(deep=True)
    network.services = []
    network.links = []

    with pytest.raises(ValueError, match="СЃРµС‚СЊ РЅРµ СЃРѕРґРµСЂР¶РёС‚ СЃРµСЂРІРёСЃРѕРІ"):
        services_to_puml(network)


def test_criticality_profile_without_services():
    network = load_json(project_root / "network.json").model_copy(deep=True)
    network.services = []
    network.links = []

    with pytest.raises(ValueError, match="СЃРµС‚СЊ РЅРµ СЃРѕРґРµСЂР¶РёС‚ СЃРµСЂРІРёСЃРѕРІ"):
        criticality_to_puml(network)

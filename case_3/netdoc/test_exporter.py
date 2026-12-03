from pathlib import Path
from netdoc.exporter import save_puml
from netdoc.loader import load_json
from netdoc.generators import network_to_puml


def test_save_puml():
    network = load_json("network.json")
    file_path = Path("test_network.puml")

    save_puml(network, file_path, network_to_puml)

    assert file_path.exists()

    content = file_path.read_text(encoding="utf-8")
    assert "@startuml" in content
    assert "@enduml" in content
    assert "tcp:8082" in content

    file_path.unlink()


from pathlib import Path

import netdoc.exporter as exporter


def prepare_project(tmp_path):
    project_root = tmp_path
    tools_dir = project_root / "tools"
    tools_dir.mkdir()

    jar_file = tools_dir / "plantuml-1.2026.10.jar"
    jar_file.touch()

    exporter.__file__ = str(project_root / "netdoc" / "exporter.py")

    return project_root


def test_save_png(tmp_path, monkeypatch):
    prepare_project(tmp_path)

    puml_file = tmp_path / "network.puml"
    puml_file.write_text("@startuml\n@enduml", encoding="utf-8")

    monkeypatch.setattr(exporter.shutil, "which", lambda _: "java")

    def fake_run(command, check):
        assert check is True
        Path(command[-1]).with_suffix(".png").touch()

    monkeypatch.setattr(exporter.subprocess, "run", fake_run)

    result = exporter.save_png(puml_file)

    assert result == puml_file.with_suffix(".png")
    assert result.exists()


def test_save_png_without_java(tmp_path, monkeypatch):
    prepare_project(tmp_path)

    puml_file = tmp_path / "network.puml"
    puml_file.touch()

    monkeypatch.setattr(exporter.shutil, "which", lambda _: None)

    try:
        exporter.save_png(puml_file)
        assert False, "Ожидалась ошибка RuntimeError"
    except RuntimeError:
        pass


def test_save_png_without_jar(tmp_path, monkeypatch):
    project_root = tmp_path
    exporter.__file__ = str(project_root / "netdoc" / "exporter.py")

    puml_file = tmp_path / "network.puml"
    puml_file.touch()

    monkeypatch.setattr(exporter.shutil, "which", lambda _: "java")

    try:
        exporter.save_png(puml_file)
        assert False, "Ожидалась ошибка FileNotFoundError"
    except FileNotFoundError:
        pass


def test_save_png_without_input(tmp_path):
    prepare_project(tmp_path)

    puml_file = tmp_path / "missing.puml"

    try:
        exporter.save_png(puml_file)
        assert False, "Ожидалась ошибка FileNotFoundError"
    except FileNotFoundError:
        pass


def test_save_png_not_created(tmp_path, monkeypatch):
    prepare_project(tmp_path)

    puml_file = tmp_path / "network.puml"
    puml_file.touch()

    monkeypatch.setattr(exporter.shutil, "which", lambda _: "java")
    monkeypatch.setattr(exporter.subprocess, "run", lambda *args, **kwargs: None)

    try:
        exporter.save_png(puml_file)
        assert False, "Ожидалась ошибка FileNotFoundError"
    except FileNotFoundError:
        pass

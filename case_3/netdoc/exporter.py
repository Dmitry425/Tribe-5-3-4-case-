import subprocess
from pathlib import Path
import shutil

def save_puml(network, file_path, generator):
    puml_text = generator(network)
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(puml_text)
        
def save_png(file_path):
    file_path = Path(file_path).resolve()
    if not file_path.exists():
        raise FileNotFoundError(f"PUML файл не найден: {file_path}")
    project_root = Path(__file__).parent.parent
    plantuml_jar = project_root / "tools" / "plantuml-1.2026.10.jar"
    java_path = shutil.which("java")
    if java_path is None:
        raise RuntimeError("Java 11 или новее не найдена. Установите Java и добавьте её в PATH.")
    if not plantuml_jar.exists():
        raise FileNotFoundError(f"PlantUML JAR не найден: {plantuml_jar}")
    subprocess.run([java_path, "-jar", str(plantuml_jar), str(file_path)],check=True)
    png_path = file_path.with_suffix(".png")
    if not png_path.exists():
        raise FileNotFoundError(f"PNG не был создан: {png_path}")
    return png_path
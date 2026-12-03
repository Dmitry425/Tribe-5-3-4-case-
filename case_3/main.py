from netdoc.loader import load_json,load_yaml,load_csv
from netdoc.generators import network_to_puml, services_to_puml, criticality_to_puml
from netdoc.exporter import save_puml
from pydantic import ValidationError
from pathlib import Path
import argparse

def main():
    parser = argparse.ArgumentParser(description="Генератор сетевой документации ZUNAMI")
    parser.add_argument("input_file", help = "Путь к входному файлу")
    parser.add_argument(
    "--profile",
    choices=["hosts", "services", "criticality"],
    default="hosts",
    help="Профиль генерации диаграммы"
    )
    parser_args = parser.parse_args()
    try:
        suffix = Path(parser_args.input_file).suffix
        if Path(parser_args.input_file).is_dir():
            network = load_csv(parser_args.input_file)
        elif suffix == ".yaml" or suffix == ".yml":
            network = load_yaml(parser_args.input_file)
        elif suffix == ".json":
            network = load_json(parser_args.input_file) 
        else:
            raise ValueError(f"Неподдерживаемый формат файла: {suffix}")
        if parser_args.profile == "hosts":
            generator = network_to_puml
        elif parser_args.profile == "services":
            generator = services_to_puml
        elif parser_args.profile == "criticality":
            generator = criticality_to_puml
        input_path = Path(parser_args.input_file)

        if input_path.is_dir():
            output_file = input_path.parent / f"{input_path.name}_{parser_args.profile}.puml"
        else:
            output_file = input_path.with_name(f"{input_path.stem}_{parser_args.profile}.puml")
        save_puml(network, output_file, generator)
    except FileNotFoundError:
        print("Ошибка: входной файл не найден.")

    except ValidationError as error:
        print(f"Ошибка валидации:\n{error}")

    except ValueError as error:
        print(f"Ошибка: {error}")
if __name__ == "__main__":
    main()        
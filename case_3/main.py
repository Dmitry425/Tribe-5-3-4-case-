from netdoc.loader import load_json,load_yaml
from netdoc.exporter import save_puml
from pydantic import ValidationError
from pathlib import Path
import argparse

def main():
    parser = argparse.ArgumentParser(description="Генератор сетевой документации ZUNAMI")
    parser.add_argument("input_file", help = "Путь к входному файлу")
    parser_args = parser.parse_args()
    try:
        suffix = Path(parser_args.input_file).suffix
        if suffix == ".json":
            network = load_json(parser_args.input_file)
        elif suffix == ".yaml" or suffix == ".yml":
            network = load_yaml(parser_args.input_file)
        else:
            raise ValueError(f"Неподдерживаемый формат файла: {suffix}")
        output_file = Path(parser_args.input_file).with_suffix(".puml")
        save_puml(network,output_file)
    except FileNotFoundError:
        print("Ошибка: входной файл не найден.")

    except ValidationError as error:
        print(f"Ошибка валидации:\n{error}")

    except ValueError as error:
        print(f"Ошибка: {error}")
if __name__ == "__main__":
    main()
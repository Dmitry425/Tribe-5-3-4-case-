from netdoc.loader import load_json,load_yaml,load_csv
from netdoc.generators import network_to_puml, services_to_puml, criticality_to_puml
from netdoc.exporter import save_puml, save_png
from pydantic import ValidationError
from pathlib import Path
from json import JSONDecodeError
from yaml import YAMLError
import sys
import subprocess
import argparse

def main():
    parser = argparse.ArgumentParser(description="Р“РµРЅРµСЂР°С‚РѕСЂ СЃРµС‚РµРІРѕР№ РґРѕРєСѓРјРµРЅС‚Р°С†РёРё ZUNAMI")
    parser.add_argument("input_file", help = "РџСѓС‚СЊ Рє РІС…РѕРґРЅРѕРјСѓ С„Р°Р№Р»Сѓ")
    parser.add_argument(
    "--profile",
    choices=["hosts", "services", "criticality"],
    default="hosts",
    help="РџСЂРѕС„РёР»СЊ РіРµРЅРµСЂР°С†РёРё РґРёР°РіСЂР°РјРјС‹"
    )
    parser_args = parser.parse_args()
    try:
        suffix = Path(parser_args.input_file).suffix.lower()

        if Path(parser_args.input_file).is_dir():
            network = load_csv(parser_args.input_file)
        elif suffix in [".yaml", ".yml"]:
            network = load_yaml(parser_args.input_file)
        elif suffix == ".json":
            network = load_json(parser_args.input_file)
        else:
            raise ValueError(f"РќРµРїРѕРґРґРµСЂР¶РёРІР°РµРјС‹Р№ С„РѕСЂРјР°С‚ С„Р°Р№Р»Р°: {suffix}")

        if parser_args.profile == "hosts":
            generator = network_to_puml
        elif parser_args.profile == "services":
            generator = services_to_puml
        else:
            generator = criticality_to_puml

        input_path = Path(parser_args.input_file)

        if input_path.is_dir():
            output_file = input_path.parent / f"{input_path.name}_{parser_args.profile}.puml"
        else:
            output_file = input_path.with_name(
                f"{input_path.stem}_{parser_args.profile}.puml"
            )

        save_puml(network, output_file, generator)
        png_file = save_png(output_file)
        print(f"PNG СЃРѕС…СЂР°РЅС‘РЅ: {png_file}")

    except FileNotFoundError as error:
        print(f"РћС€РёР±РєР°: {error}", file=sys.stderr)
        sys.exit(1)

    except ValidationError as error:
        errors = error.errors(include_input=False,include_context=False)
        print(f"РћС€РёР±РєР° РІР°Р»РёРґР°С†РёРё: {errors}", file=sys.stderr)
        sys.exit(1)

    except RuntimeError as error:
        print(f"РћС€РёР±РєР° Р·Р°РїСѓСЃРєР° PlantUML: {error}", file=sys.stderr)
        sys.exit(1)

    except subprocess.CalledProcessError as error:
        print(f"РћС€РёР±РєР° РіРµРЅРµСЂР°С†РёРё PNG: {error}", file=sys.stderr)
        sys.exit(1)

    except JSONDecodeError:
        print("РћС€РёР±РєР°: РЅРµРєРѕСЂСЂРµРєС‚РЅС‹Р№ JSON-С„Р°Р№Р»", file=sys.stderr)
        sys.exit(1)

    except YAMLError:
        print("РћС€РёР±РєР°: РЅРµРєРѕСЂСЂРµРєС‚РЅС‹Р№ YAML-С„Р°Р№Р»", file=sys.stderr)
        sys.exit(1)
    except ValueError as error:
        print(f"РћС€РёР±РєР°: {error}", file=sys.stderr)
        sys.exit(1)
if __name__ == "__main__":
    main()

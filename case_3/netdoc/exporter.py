def save_puml(network, file_path, generator):
    puml_text = generator(network)
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(puml_text)
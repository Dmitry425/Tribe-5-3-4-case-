from netdoc.generators import network_to_puml

def save_puml(network,file_path):
    puml_text = network_to_puml(network)
    with open(file_path,"w",encoding="utf-8") as f:
        f.write(puml_text)
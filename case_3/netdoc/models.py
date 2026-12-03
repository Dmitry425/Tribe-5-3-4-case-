from pydantic import BaseModel, IPvAnyAddress, Field, model_validator
from typing import Literal

class Host(BaseModel):
    id : str
    name : str
    ip : IPvAnyAddress

class Service(BaseModel):
    id : str
    name : str
    host_id : str
    criticality : Literal["low","medium","high","critical"]
    
class Link(BaseModel):
    from_service_id : str
    to_service_id : str
    protocol : str
    port : int = Field(ge = 1,le = 65535)

class Network(BaseModel):
    schema_version : str
    hosts : list[Host]
    services : list[Service]
    links : list[Link]
    
    @model_validator(mode="after")
    def validate_network(self):
        host_ids = []
        for host in self.hosts:
            host_ids.append(host.id)
            
        for service in self.services:
            if service.host_id not in host_ids:
                raise ValueError(f"Сервис '{service.id}' ссылается на несуществующий хост '{service.host_id}'")
        
        
        service_ids = []
        for service in self.services:
            service_ids.append(service.id)

        for link in self.links:
            if link.from_service_id not in service_ids:
                raise ValueError(f"Начальный сервис '{link.from_service_id}' в соединении не существует")

            if link.to_service_id not in service_ids:
                raise ValueError(f"Конечный сервис '{link.to_service_id}' в соединении не существует")
        return self
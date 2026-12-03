from pydantic import BaseModel


class PlantillaCrearReq(BaseModel):
    numero_id: str
    nombre: str
    idioma: str = "es_MX"
    categoria: str = "UTILITY"
    cuerpo: str
    variables_ejemplo: list[str] = []
    footer: str | None = None
    encabezado_tipo: str | None = None      # texto | imagen | video | documento
    encabezado_texto: str | None = None
    encabezado_ruta: str | None = None      # file from /whatsapp2/medios
    botones: list[dict] = []                # {tipo: respuesta|liga|llamar, texto, url?, telefono?}


class PlantillaEnviarReq(BaseModel):
    conversacion_id: str
    nombre: str
    idioma: str
    variables: list[str] = []

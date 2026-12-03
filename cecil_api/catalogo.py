"""Catálogo único de operaciones de Cecil.

Cada operación se declara UNA vez (nombre, módulo, lectura/escritura, ruta
HTTP, esquema de entrada y función). De aquí salen las rutas REST, el OpenAPI,
las herramientas del MCP y la app de Zapier: agregar una operación aquí la
publica en los tres sin tocar nada más.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from cecil_api.errores import ErrorCecil

MODULOS: dict[str, str] = {
    "perfil": "Tu cuenta y tu empresa",
    "equipo": "Miembros de tu empresa",
    "propiedades": "Inventario de inmuebles",
    "contactos": "Contactos, clientes y leads (CRM)",
    "tareas": "Tareas y citas",
    "notas": "Notas e historial de contactos e inmuebles",
    "whatsapp": "Conversaciones de WhatsApp",
    "estadisticas": "Estadísticas del negocio",
    "finanzas": "Ingresos, gastos y comisiones",
    "cierres": "Cierres y comisiones por cobrar",
    "campanas": "Campañas de Facebook/Instagram y de WhatsApp",
    "isr": "Cálculo de ISR por venta de inmuebles (México)",
    "acm": "Análisis comparativo de mercado",
}

Ejecutor = Callable[[Any, dict], Awaitable[Any]]


@dataclass(frozen=True)
class Operacion:
    nombre: str
    titulo: str
    descripcion: str
    modulo: str
    accion: str                 # "leer" | "escribir"
    metodo: str                 # GET | POST | PATCH | DELETE
    ruta: str                   # relativa a /v1, p. ej. "/propiedades/{id}"
    propiedades: dict[str, dict]
    requeridos: tuple[str, ...]
    ejecutar: Ejecutor
    destructiva: bool = False   # borra o no se puede deshacer
    externa: bool = False       # sale de Cecil (manda WhatsApp, gasta créditos…)
    zapier: tuple[dict, ...] = field(default_factory=tuple)

    @property
    def parametros_ruta(self) -> list[str]:
        return re.findall(r"{(\w+)}", self.ruta)

    def esquema(self) -> dict:
        esquema: dict[str, Any] = {"type": "object", "properties": self.propiedades, "additionalProperties": False}
        if self.requeridos:
            esquema["required"] = list(self.requeridos)
        return esquema


REGISTRO: dict[str, Operacion] = {}


def operacion(*, nombre: str, titulo: str, descripcion: str, modulo: str, accion: str,
              metodo: str, ruta: str, propiedades: Optional[dict] = None,
              requeridos: tuple[str, ...] = (), destructiva: bool = False,
              externa: bool = False, zapier: tuple[dict, ...] = ()) -> Callable[[Ejecutor], Ejecutor]:
    if modulo not in MODULOS:
        raise ValueError(f"Módulo desconocido: {modulo}")
    if accion not in ("leer", "escribir"):
        raise ValueError(f"Acción desconocida: {accion}")
    if not re.match(r"^[a-z][a-z0-9_]{2,63}$", nombre):
        raise ValueError(f"Nombre no válido: {nombre}")

    def registrar(funcion: Ejecutor) -> Ejecutor:
        if nombre in REGISTRO:
            raise ValueError(f"Operación duplicada: {nombre}")
        op = Operacion(nombre, titulo, descripcion, modulo, accion, metodo.upper(), ruta,
                       dict(propiedades or {}), tuple(requeridos), funcion, destructiva, externa, tuple(zapier))
        faltan = [p for p in op.parametros_ruta if p not in op.propiedades or p not in op.requeridos]
        if faltan:
            raise ValueError(f"{nombre}: parámetros de ruta sin declarar como requeridos: {faltan}")
        REGISTRO[nombre] = op
        return funcion

    return registrar


def operaciones() -> list[Operacion]:
    cargar()
    return sorted(REGISTRO.values(), key=lambda o: (list(MODULOS).index(o.modulo), o.nombre))


def obtener(nombre: str) -> Optional[Operacion]:
    cargar()
    return REGISTRO.get(nombre)


def cargar() -> None:
    """Importa los módulos que registran operaciones (una sola vez)."""
    from cecil_api import ops_crm, ops_negocio, ops_acm_isr  # noqa: F401


# ── Atajos para declarar esquemas ──────────────────────────────────────────

def texto(descripcion: str, **extra) -> dict:
    return {"type": "string", "description": descripcion, **extra}


def entero(descripcion: str, **extra) -> dict:
    return {"type": "integer", "description": descripcion, **extra}


def numero(descripcion: str, **extra) -> dict:
    return {"type": "number", "description": descripcion, **extra}


def booleano(descripcion: str, **extra) -> dict:
    return {"type": "boolean", "description": descripcion, **extra}


def lista(descripcion: str, **extra) -> dict:
    return {"type": "array", "items": {"type": "string"}, "description": descripcion, **extra}


def opciones(descripcion: str, valores: list[str], **extra) -> dict:
    return {"type": "string", "enum": valores, "description": descripcion, **extra}


ID = texto("Identificador (id) del registro.")
LIMITE = entero("Cuántos resultados regresar (1-200).", minimum=1, maximum=200, default=50)
DESPLAZAMIENTO = entero("Cuántos resultados saltar, para paginar.", minimum=0, default=0)
FECHA = "Fecha AAAA-MM-DD"


# ── Validación de entrada ──────────────────────────────────────────────────

_VERDADEROS = {"true", "1", "si", "sí", "yes", "on"}
_FALSOS = {"false", "0", "no", "off"}


def _convertir(nombre: str, valor: Any, esquema: dict) -> Any:
    tipo = esquema.get("type")
    if valor is None:
        return None
    try:
        if tipo == "integer":
            if isinstance(valor, bool):
                raise ValueError
            if isinstance(valor, float) and not valor.is_integer():
                raise ValueError
            valor = int(str(valor).strip()) if not isinstance(valor, (int, float)) else int(valor)
            if "minimum" in esquema and valor < esquema["minimum"]:
                raise ErrorCecil(400, f"{nombre} debe ser al menos {esquema['minimum']}.")
            if "maximum" in esquema and valor > esquema["maximum"]:
                raise ErrorCecil(400, f"{nombre} debe ser como máximo {esquema['maximum']}.")
        elif tipo == "number":
            if isinstance(valor, bool):
                raise ValueError
            valor = float(str(valor).replace(",", "").replace("$", "").strip()) if isinstance(valor, str) else float(valor)
        elif tipo == "boolean":
            if isinstance(valor, str):
                bajo = valor.strip().lower()
                if bajo in _VERDADEROS:
                    valor = True
                elif bajo in _FALSOS:
                    valor = False
                else:
                    raise ValueError
            elif not isinstance(valor, bool):
                raise ValueError
        elif tipo == "array":
            if isinstance(valor, str):
                valor = [v.strip() for v in valor.split(",") if v.strip()]
            if not isinstance(valor, list):
                raise ValueError
            valor = [str(v) for v in valor][:500]
        elif tipo == "object":
            if not isinstance(valor, dict):
                raise ValueError
        else:  # string
            if isinstance(valor, (dict, list)):
                raise ValueError
            valor = str(valor)
            if len(valor) > 20000:
                raise ErrorCecil(400, f"{nombre} es demasiado largo.")
    except ErrorCecil:
        raise
    except (ValueError, TypeError):
        raise ErrorCecil(400, f"Valor no válido en {nombre}: se esperaba {tipo}.")
    if "enum" in esquema and valor not in esquema["enum"]:
        raise ErrorCecil(400, f"{nombre} debe ser uno de: {', '.join(map(str, esquema['enum']))}.")
    return valor


def validar(op: Operacion, entrada: Optional[dict]) -> dict:
    entrada = dict(entrada or {})
    desconocidos = [k for k in entrada if k not in op.propiedades]
    if desconocidos:
        raise ErrorCecil(400, f"Campos no reconocidos en {op.nombre}: {', '.join(sorted(desconocidos))}.")
    salida: dict[str, Any] = {}
    for nombre, esquema in op.propiedades.items():
        if nombre in entrada and entrada[nombre] not in (None, ""):
            salida[nombre] = _convertir(nombre, entrada[nombre], esquema)
        elif "default" in esquema:
            salida[nombre] = esquema["default"]
    faltan = [r for r in op.requeridos if salida.get(r) in (None, "", [])]
    if faltan:
        raise ErrorCecil(400, f"Faltan datos para {op.nombre}: {', '.join(faltan)}.")
    return salida

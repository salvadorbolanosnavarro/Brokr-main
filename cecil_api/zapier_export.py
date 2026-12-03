"""Exporta el catálogo para la app de Zapier (zapier/cecil/catalogo.json).

    python -m cecil_api.zapier_export          # reescribe el archivo
    python -m cecil_api.zapier_export --check  # falla si está desactualizado

La app de Zapier no define nada a mano: arma sus triggers, acciones y
búsquedas a partir de este archivo, que a su vez sale del catálogo único.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from cecil_api.catalogo import MODULOS, operaciones

DESTINO = Path(__file__).resolve().parents[1] / "zapier" / "cecil" / "catalogo.json"


def exportar() -> dict:
    salida = {"modulos": MODULOS, "triggers": [], "acciones": [], "busquedas": []}
    for op in operaciones():
        for z in op.zapier:
            entrada = {
                "clave": z["clave"], "etiqueta": z["etiqueta"], "descripcion": z["descripcion"],
                "operacion": op.nombre, "metodo": op.metodo, "ruta": "/v1" + op.ruta,
                "modulo": op.modulo, "accion": op.accion,
                "campos": [], "lista": z.get("lista"), "args": z.get("args") or {},
                "id_compuesto": z.get("id_compuesto"),
            }
            nombres = z.get("campos") if z["tipo"] == "busqueda" else (
                [] if z["tipo"] == "trigger" else list(op.propiedades))
            for nombre in nombres:
                esquema = op.propiedades[nombre]
                entrada["campos"].append({
                    "clave": nombre, "descripcion": esquema.get("description", ""), "tipo": esquema.get("type", "string"),
                    "opciones": esquema.get("enum") or (esquema.get("items") or {}).get("enum"),
                    "requerido": nombre in op.requeridos, "defecto": esquema.get("default"),
                })
            destino = {"trigger": "triggers", "accion": "acciones", "busqueda": "busquedas"}[z["tipo"]]
            salida[destino].append(entrada)
    for llave in ("triggers", "acciones", "busquedas"):
        salida[llave].sort(key=lambda e: e["clave"])
    return salida


def texto() -> str:
    return json.dumps(exportar(), ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    if "--check" in sys.argv:
        if not DESTINO.exists() or DESTINO.read_text(encoding="utf-8") != texto():
            sys.exit("zapier/cecil/catalogo.json está desactualizado: corre python -m cecil_api.zapier_export")
        print("catalogo.json al día")
    else:
        DESTINO.parent.mkdir(parents=True, exist_ok=True)
        DESTINO.write_text(texto(), encoding="utf-8")
        print(f"Escrito {DESTINO}")

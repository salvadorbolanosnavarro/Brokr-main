"""Relleno de inmuebles que ya se habían importado de EasyBroker: completa
comisión, colaboración, dirección, fecha de alta y detalles SÓLO donde Cecil está vacío.

Por omisión simula. No toca updated_at (Estadísticas lo usa como fecha de
cierre) ni ninguna otra columna. Se corre con scripts/relleno_easybroker.py.
"""
from __future__ import annotations

import asyncio
import time
from collections import Counter
from typing import Any, Awaitable, Callable

from core.easybroker import _EB_LOTE, _EB_PAUSA_LOTE
from core.easybroker_mapping import _eb_to_brokr, _split_street
from core.eb_comercial import cambios_relleno, comision_sin_columna, leer_previos


def mal_separada(full: dict, fila: dict, mapeado: dict) -> bool:
    """La dirección que hay en Cecil es exactamente la que partió el importador
    anterior y hoy se leería distinta. Tiene valor, así que no se toca: se reporta."""
    loc = full.get("location") if isinstance(full.get("location"), dict) else {}
    calle, num, _ = _split_street(loc.get("street") or "")
    return bool(num and fila.get("calle") == calle and fila.get("num_exterior") == num
                and (mapeado["calle"], mapeado["num_exterior"]) != (calle, num))


async def rellenar_org(org_id: str, eb_get: Callable[[str], Awaitable[Any]], db, *, ejecutar: bool = False) -> dict:
    """``eb_get(ruta)`` regresa la respuesta de la API de EasyBroker o None."""
    filas, hay_columnas = await leer_previos(
        db.get, {"org_id": f"eq.{org_id}", "eb_public_id": "not.is.null", "order": "id.asc"},
        ("id", "eb_public_id", "updated_at"), timeout=60)
    if ejecutar and not hay_columnas:
        raise RuntimeError("Falta correr migracion-easybroker-comisiones.sql en Supabase.")
    rep: dict = {"org_id": org_id, "ejecutado": ejecutar, "inmuebles": len(filas), "por_columna": Counter(),
                 "cambios": [], "sin_cambios": 0, "aplicados": 0, "no_estan_en_easybroker": [], "errores": [],
                 "cambiaron_mientras": [], "direccion_mal_separada": [], "comision_por_capturar": []}
    for i in range(0, len(filas), _EB_LOTE):
        lote, t0 = filas[i:i + _EB_LOTE], time.monotonic()
        respuestas = await asyncio.gather(*[eb_get(f"/properties/{f['eb_public_id']}") for f in lote])
        for fila, r in zip(lote, respuestas):
            pid = fila["eb_public_id"]
            if r is not None and r.status_code == 401:
                raise RuntimeError("EasyBroker rechazó la API key de esta cuenta.")
            if r is not None and r.status_code == 404:
                rep["no_estan_en_easybroker"].append(pid)
                continue
            if r is None or r.status_code != 200:
                rep["errores"].append({"id": pid, "status": getattr(r, "status_code", None)})
                continue
            full = r.json()
            mapeado = _eb_to_brokr(full, "")
            if mal_separada(full, fila, mapeado):
                rep["direccion_mal_separada"].append({
                    "id": pid, "cecil": [fila.get("calle"), fila.get("num_exterior"), fila.get("num_interior")],
                    "easybroker": [mapeado["calle"], mapeado["num_exterior"], mapeado["num_interior"]]})
            if comision_sin_columna(full):
                rep["comision_por_capturar"].append(pid)
            cambios = cambios_relleno(mapeado, fila)
            if not cambios:
                rep["sin_cambios"] += 1
                continue
            rep["cambios"].append({"id": fila["id"], "eb_public_id": pid, "llenar": cambios})
            rep["por_columna"].update(cambios.keys())
            if ejecutar:
                # Si alguien editó la ficha entre la lectura y este momento, no se toca.
                visto = f"eq.{fila['updated_at']}" if fila.get("updated_at") else "is.null"
                hechas = await db.patch("propiedades", {"id": f"eq.{fila['id']}", "org_id": f"eq.{org_id}", "updated_at": visto},
                                        cambios, prefer="return=representation", timeout=20)
                if hechas:
                    rep["aplicados"] += 1
                else:
                    rep["cambiaron_mientras"].append(pid)
        resto = _EB_PAUSA_LOTE - (time.monotonic() - t0)
        if resto > 0 and i + _EB_LOTE < len(filas):
            await asyncio.sleep(resto)
    rep["por_columna"] = dict(rep["por_columna"])
    return rep

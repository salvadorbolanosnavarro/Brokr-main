"""Junta los contactos duplicados (por teléfono o correo) de una cuenta.

Por defecto NO cambia nada: imprime el plan. Con --aplicar lo ejecuta.

    python scripts/dedupe_contactos_cuenta.py salvadorbolanosnavarro@gmail.com
    python scripts/dedupe_contactos_cuenta.py salvadorbolanosnavarro@gmail.com --aplicar

Alcance: los contactos de la organización de la cuenta (--alcance org, por
defecto), o sólo los que creó esa persona (--alcance usuario).

Qué hace con cada grupo (ver core/contactos_dedupe.py):
  1. Completa al que se queda con lo que le falta (y suma etiquetas/notas).
  2. Mueve al que se queda todo lo que apuntaba a los duplicados: notas,
     tareas, ligas con inmuebles, cierres, ACM, alertas, buzón, finanzas,
     firmas, requerimientos, PLD.
  3. Guarda el respaldo de cada duplicado (fila completa) en
     contactos_fusionados, con su eb_id, y lo borra.
Es repetible: si se corta, volver a correrlo retoma lo que falte.

Necesita SUPABASE_URL y SUPABASE_SERVICE_KEY en el entorno.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from core import database as db  # noqa: E402
from core.contactos_dedupe import REFERENCIAS, UNICAS, planear  # noqa: E402

SELECT = ("id,user_id,org_id,nombre,telefono,wa,email,empresa,fuente,probabilidad,calle,mpio,cp,asignado_a,"
          "estatus,puesto,notas,etiquetas,es_potencial,created_at,eb_id,eb_estatus")


async def cuenta(email: str) -> tuple[str, str | None]:
    filas = await db.get_rows("usuarios", {"email": f"eq.{email.strip().lower()}", "select": "id", "limit": "1"})
    if not filas:
        filas = await db.get_rows("usuarios", {"email": f"ilike.{email.strip()}", "select": "id", "limit": "1"})
    if not filas:
        raise SystemExit(f"No encontré la cuenta {email}.")
    uid = filas[0]["id"]
    org = await db.get_rows("organizacion_miembros", {"user_id": f"eq.{uid}", "activo": "eq.true",
                                                      "select": "org_id", "limit": "1"})
    return uid, (org[0]["org_id"] if org else None)


async def _existe(tabla: str, columna: str) -> bool:
    try:
        await db.get_rows(tabla, {"select": columna, "limit": "1"})
        return True
    except httpx.HTTPStatusError:
        return False


def _lista(ids) -> str:
    return "in.(" + ",".join(f'"{i}"' for i in ids) + ")"


async def mover_referencias(queda: str, van: list[str], tablas: list[tuple[str, str]]) -> dict:
    movidas: dict = {}
    for tabla, col in tablas:
        if tabla in UNICAS:
            otra = UNICAS[tabla]
            ya = {r[otra] for r in await db.get_rows(tabla, {col: f"eq.{queda}", "select": otra})}
            choques = [r["id"] for r in await db.get_rows(tabla, {col: _lista(van), "select": f"id,{otra}"})
                       if r.get(otra) in ya]
            if choques:
                await db.delete_rows(tabla, {"id": _lista(choques)})
        filas = await db.patch_rows(tabla, {col: _lista(van)}, {col: queda}, prefer="return=representation")
        if filas:
            movidas[f"{tabla}.{col}"] = len(filas)
    return movidas


async def aplicar(plan: dict, org_id: str | None) -> dict:
    tablas = [t for t in REFERENCIAS if await _existe(*t)]
    hechas = 0
    for f in plan["fusiones"]:
        respaldo = await db.get_rows("contactos", {"id": _lista(f["van"]), "select": "*"})
        if not respaldo:
            continue   # ya se aplicó en una corrida anterior
        if f["parche"]:
            await db.patch_rows("contactos", {"id": f"eq.{f['queda']}"}, f["parche"])
        await mover_referencias(f["queda"], f["van"], tablas)
        por_id = {r["id"]: r for r in respaldo}
        await db.upsert_rows("contactos_fusionados", [
            {"org_id": org_id, "contacto_id": f["queda"], **x, "datos": por_id.get(x["contacto_borrado_id"])}
            for x in f["fusionados"] if x["contacto_borrado_id"] in por_id],
            conflict="contacto_borrado_id", prefer="resolution=merge-duplicates,return=minimal")
        await db.delete_rows("contactos", {"id": _lista(list(por_id))})
        hechas += 1
    return {"grupos_aplicados": hechas, "tablas_revisadas": [f"{t}.{c}" for t, c in tablas]}


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("email")
    ap.add_argument("--alcance", choices=("org", "usuario"), default="org")
    ap.add_argument("--aplicar", action="store_true", help="ejecutar (sin esto sólo muestra el plan)")
    ap.add_argument("--salida", help="guardar el plan completo en este JSON")
    a = ap.parse_args()
    if not os.environ.get("SUPABASE_SERVICE_KEY"):
        raise SystemExit("Falta SUPABASE_SERVICE_KEY.")

    uid, org_id = await cuenta(a.email)
    filtro = {"org_id": f"eq.{org_id}"} if a.alcance == "org" and org_id else {"user_id": f"eq.{uid}"}
    try:
        contactos = await db.get_rows("contactos", {**filtro, "select": SELECT}, timeout=120)
    except httpx.HTTPStatusError:
        contactos = await db.get_rows("contactos", {**filtro, "select": SELECT.replace(",eb_id,eb_estatus", "")}, timeout=120)
    plan = planear(contactos)
    print(f"Cuenta {a.email} · alcance {a.alcance} ({'org ' + org_id if 'org_id' in filtro else 'usuario ' + uid})")
    print(f"Contactos: {plan['total']} · grupos duplicados: {plan['grupos']} · se borrarían: {plan['a_borrar']}")
    if plan["sospechosas"]:
        print("Teléfonos/correos compartidos por demasiados contactos (NO se juntan):")
        for k, n in sorted(plan["sospechosas"].items(), key=lambda x: -x[1])[:20]:
            print(f"  {k}: {n}")
    for f in plan["fusiones"][:15]:
        print(f"  queda {f['queda']} ← {', '.join(f['van'])}  [{', '.join(f['llaves'])}]")
    if a.salida:
        Path(a.salida).write_text(json.dumps(plan, ensure_ascii=False, indent=1, default=str))
        print(f"Plan completo en {a.salida}")
    if not a.aplicar:
        print("Simulación: no se cambió nada. Agrega --aplicar para ejecutarlo.")
        return
    print(json.dumps(await aplicar(plan, org_id), ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())

#!/usr/bin/env python3
"""Relleno de inmuebles ya importados de EasyBroker (core/eb_relleno.py).

Simular (no escribe nada en la base):
    python -m scripts.relleno_easybroker --org UUID --salida reporte.json
Ejecutar, sólo con aprobación:
    python -m scripts.relleno_easybroker --org UUID --salida hecho.json --ejecutar

Usa la API key de EasyBroker guardada en cada cuenta y las variables del
servidor. --org se puede repetir; cada cuenta se nombra a propósito.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.easybroker import EB_BASE, _eb_get_reintentos, eb_headers  # noqa: E402
from core.eb_migracion_job import Db  # noqa: E402
from core.eb_relleno import rellenar_org  # noqa: E402


async def correr(orgs: list[str], ejecutar: bool) -> list[dict]:
    db, reportes = Db(), []
    async with httpx.AsyncClient(timeout=30) as http:
        for org in orgs:
            llaves = await db.get("user_integrations", {"org_id": f"eq.{org}", "provider": "eq.easybroker",
                                                        "select": "api_key", "limit": "1"})
            llave = (llaves[0].get("api_key") or "").strip() if llaves else ""
            if not llave:
                reportes.append({"org_id": org, "error": "La cuenta no tiene API key de EasyBroker."})
                continue

            async def eb_get(ruta, _llave=llave):
                return await _eb_get_reintentos(http, EB_BASE + ruta, eb_headers(_llave))
            try:
                reportes.append(await rellenar_org(org, eb_get, db, ejecutar=ejecutar))
            except Exception as e:  # una cuenta con problemas no detiene a las demás
                reportes.append({"org_id": org, "error": str(e)[:300]})
    return reportes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--org", action="append", required=True)
    ap.add_argument("--salida", required=True, help="reporte JSON con cada campo por llenar")
    ap.add_argument("--ejecutar", action="store_true")
    a = ap.parse_args()
    reportes = asyncio.run(correr(a.org, a.ejecutar))
    Path(a.salida).write_text(json.dumps(reportes, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in reportes:
        if r.get("error"):
            print(f"{r['org_id']}: ERROR {r['error']}")
            continue
        print(f"{r['org_id']}: {'EJECUTADO' if r['ejecutado'] else 'SIMULACIÓN'} · {r['inmuebles']} inmuebles · "
              f"{len(r['cambios'])} por llenar · {r['aplicados']} aplicados · {len(r['errores'])} errores · "
              f"{len(r['direccion_mal_separada'])} con dirección mal separada (no se tocan)")
        print("   " + json.dumps(r["por_columna"], ensure_ascii=False))
    return 1 if any(r.get("error") or r.get("errores") for r in reportes) else 0


if __name__ == "__main__":
    raise SystemExit(main())

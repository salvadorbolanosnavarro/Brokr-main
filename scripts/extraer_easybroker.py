"""Saca TODO de una cuenta de EasyBroker por su conector oficial y lo sube al
paquete de la migración (eb_paquete) para que el trabajo persistente lo importe.

Pasos (cada uno se puede repetir; si se corta, retoma donde iba):

  1. Conectar (una vez): abre la liga, inicia sesión en EasyBroker y da
     «Permitir acceso». El navegador vuelve a una dirección 127.0.0.1 que no
     carga: copia esa dirección completa y pásala con --direccion.
       python scripts/extraer_easybroker.py conectar
       python scripts/extraer_easybroker.py conectar --direccion "http://127.0.0.1:8765/callback?code=..."
     (En tu computadora puedes usar --esperar y la captura sola.)

  2. Extraer (solo lee EasyBroker; guarda en un archivo local):
       python scripts/extraer_easybroker.py extraer
       python scripts/extraer_easybroker.py extraer --entidades tarea evento

  3. Revisar qué tan completo quedó:
       python scripts/extraer_easybroker.py estado

  4. Subir al paquete (necesita migracion-easybroker-completa.sql corrido y
     SUPABASE_URL / SUPABASE_SERVICE_KEY). Sin --aplicar solo dice qué subiría:
       python scripts/extraer_easybroker.py subir correo@cuenta.com --aplicar

El archivo local (por omisión ~/.cecil/eb_extraccion.sqlite, permisos 600)
tiene datos personales y la sesión de EasyBroker: bórralo al terminar.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from core.eb_arranque import Arranque, CupoAgotado, ESTATUS_ARRANQUE  # noqa: E402
from core.eb_extractor import Almacen, Extractor  # noqa: E402
from core.eb_mcp_cliente import (ClienteMCP, Credenciales, ErrorConector, REDIRECT,  # noqa: E402
                                 canjear, codigo_de, url_autorizacion)

RUTA = Path.home() / ".cecil" / "eb_extraccion.sqlite"
ORDEN = ["contacto", "tarea", "evento", "operacion", "interes", "lista", "conversacion"]


def _avisar(m: str) -> None:
    print(m, flush=True)


async def _esperar_codigo() -> str:
    """Servidor mínimo en 127.0.0.1:8765 que recibe la vuelta del navegador."""
    fut: asyncio.Future = asyncio.get_running_loop().create_future()

    async def atender(reader, writer):
        linea = (await reader.readline()).decode(errors="ignore")
        ruta = linea.split(" ")[1] if " " in linea else ""
        writer.write(("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
                      "<h3>Listo. Ya puedes cerrar esta ventana.</h3>").encode())
        await writer.drain()
        writer.close()
        if "code=" in ruta and not fut.done():
            fut.set_result("http://127.0.0.1:8765" + ruta)

    srv = await asyncio.start_server(atender, "127.0.0.1", 8765)
    async with srv:
        return await fut


async def conectar(al: Almacen, direccion: str | None, esperar: bool) -> None:
    cred = Credenciales(al)
    async with httpx.AsyncClient(timeout=30) as http:
        if not direccion:
            url = await url_autorizacion(http, cred)
            print("Abre esta liga, inicia sesión en EasyBroker y da «Permitir acceso»:\n")
            print(url + "\n")
            if not esperar:
                print(f"Al terminar el navegador irá a {REDIRECT}?code=... (no carga). Copia esa dirección y corre:\n"
                      '  python scripts/extraer_easybroker.py conectar --direccion "<la dirección>"')
                return
            direccion = await _esperar_codigo()
        codigo = codigo_de(direccion, cred.get().get("estado"))
        await canjear(http, cred, codigo)
    cli = ClienteMCP(cred)
    try:
        cuenta = await cli.llamar("get_account", {})
    finally:
        await cli.cerrar()
    agente = cuenta.get("agent") or cuenta.get("user") or {}
    print("Conectado a EasyBroker:", agente.get("name") or "", "·", (cuenta.get("agency") or {}).get("name") or "")


async def extraer(al: Almacen, entidades: list[str], desde: date, hasta: date, pausa: float) -> None:
    cli = ClienteMCP(Credenciales(al), pausa=pausa)
    x = Extractor(cli.llamar, al, agentes=al.valor("agentes"), avisar=_avisar)
    try:
        if not x.agentes:
            await x.cargar_agentes()
        _avisar(f"Equipo: {len(x.agentes)} personas. Leyendo los totales de control…")
        await x.controles()
        for ent in [e for e in ORDEN if e in entidades]:
            _avisar(f"— {ent}")
            if ent == "lista":
                await x.listas()
            elif ent == "conversacion":
                await x.conversaciones()
            else:
                await x.entidad(ent, desde, hasta)
            r = x.resumen()[ent]
            _avisar(f"  {ent}: {r['extraidos']} de {r['easybroker']} (llamadas hasta ahora: {x.llamadas})")
    finally:
        await cli.cerrar()
    estado(al)


async def arranque(al: Almacen, pausa: float, tope: int | None) -> None:
    """Lo mínimo para operar: inmuebles publicados y contactos activos, con notas."""
    cli = ClienteMCP(Credenciales(al), pausa=pausa)
    x = Arranque(cli.llamar, al, avisar=_avisar, tope=tope)
    cortado = None
    try:
        _avisar("— inmuebles publicados")
        await x.inmuebles(date(2008, 1, 1), date.today())
        await x.detalle_inmuebles()
        _avisar(f"— contactos {'/'.join(ESTATUS_ARRANQUE)}")
        await x.contactos()
        await x.detalle_contactos()
        _avisar("— notas e historial")
        await x.historial("contact_id", x._del_arranque(), "contactos")
        await x.historial("property_id", [i for i, _p in al.registros("inmueble")], "inmuebles")
    except CupoAgotado as err:
        cortado = str(err)
    finally:
        await cli.cerrar()
    r = x.resumen()
    print(f"\n{'entidad':<12}{'EasyBroker':>12}{'extraídos':>12}{'con notas':>11}")
    for ent in ("inmueble", "contacto"):
        v, f = r[ent], lambda n: "—" if n is None else f"{n:,}"
        print(f"{ent:<12}{f(v['easybroker']):>12}{f(v['extraidos']):>12}{f(v['con_detalle']):>11}")
    print(f"{'evento':<12}{'—':>12}{r['evento']['extraidos']:>12,}{'—':>11}")
    print(f"\nllamadas usadas en esta corrida: {r['llamadas']:,}")
    if cortado:
        print(f"\nCORTADO: {cortado}")
        print("Lo bajado queda guardado. Vuelve a correr «arranque» y retoma donde iba.")
    else:
        print("\nArranque completo.")


def estado(al: Almacen) -> None:
    x = Extractor(None, al)  # type: ignore[arg-type]
    r = x.resumen()
    r.pop("_llamadas", None)
    print(f"\n{'entidad':<14}{'EasyBroker':>12}{'extraídos':>12}{'faltan':>9}")
    for ent, v in r.items():
        f = lambda n: "—" if n is None else f"{n:,}"
        print(f"{ent:<14}{f(v['easybroker']):>12}{f(v['extraidos']):>12}{f(v['faltan']):>9}")
    falt = al.faltantes()
    if falt:
        print(f"\n{len(falt)} cortes no cuadraron (primeros 20):")
        for item in falt[:20]:
            print(f"  {item['entidad']}: {json.dumps(item['args'], ensure_ascii=False)} → "
                  f"{item['obtenido']} de {item['esperado']} ({item['motivo']})")


def lo_del_arranque(al: Almacen) -> tuple[tuple[str, ...], dict]:
    """Qué sube «subir --solo-arranque»: los contactos del arranque y sus
    eventos, nada más. El manifiesto se acota a lo que de verdad se extrajo,
    porque si se suben los totales de control completos (86,760 tareas,
    196,410 eventos) el reporte 1 a 1 compara contra ellos y declara que
    falta el 99%, justo cuando más se necesita confiar en él."""
    arranque = al.manifiestos().get(("contacto", "arranque"))
    man = {} if arranque is None else {("contacto", "total"): arranque}
    return ("contacto", "evento"), man


def registros_a_subir(al: Almacen, ent: str, solo_arranque: bool) -> list[tuple[str, dict]]:
    regs = list(al.registros(ent))
    if solo_arranque and ent == "contacto":
        return [(i, p) for i, p in regs if p.get("_arranque")]
    return regs


async def subir(al: Almacen, email: str, aplicar: bool, solo_arranque: bool = False) -> None:
    from core import database as db
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from dedupe_contactos_cuenta import cuenta
    _uid, org = await cuenta(email)
    if not org:
        raise SystemExit(f"{email} no tiene organización.")
    entidades, man = lo_del_arranque(al) if solo_arranque else (ORDEN, al.manifiestos())
    if solo_arranque:
        print("Sólo el arranque: contactos Nuevo/Contactado/Activo y sus eventos.")
        print("Los inmuebles NO van por aquí: entran por la importación REST de Broquer.\n")
    for ent in entidades:
        regs = registros_a_subir(al, ent, solo_arranque)
        n = len(regs)
        print(f"{ent}: {n} registros" + ("" if aplicar else " (sin --aplicar no se sube nada)"))
        if not aplicar or not n:
            continue
        lote: list[dict] = []
        for eb_id, payload in regs:
            lote.append({"org_id": org, "entidad": ent, "eb_id": eb_id, "payload": payload})
            if len(lote) == 200:
                await db.upsert_rows("eb_paquete", lote, conflict="org_id,entidad,eb_id",
                                     prefer="resolution=merge-duplicates,return=minimal", timeout=60)
                lote = []
        if lote:
            await db.upsert_rows("eb_paquete", lote, conflict="org_id,entidad,eb_id",
                                     prefer="resolution=merge-duplicates,return=minimal", timeout=60)
    if aplicar and man:
        await db.upsert_rows("eb_paquete_manifiesto",
                             [{"org_id": org, "entidad": e, "clave": c, "total": t} for (e, c), t in man.items()],
                             conflict="org_id,entidad,clave", prefer="resolution=merge-duplicates,return=minimal")
        print("Manifiesto subido: el reporte 1 a 1 compara contra estos totales.")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archivo", default=str(RUTA), help="almacén local (SQLite)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("conectar")
    c.add_argument("--direccion")
    c.add_argument("--esperar", action="store_true")
    e = sub.add_parser("extraer")
    e.add_argument("--entidades", nargs="+", default=ORDEN, choices=ORDEN)
    e.add_argument("--desde", default="2008-01-01")
    e.add_argument("--hasta", default=date.today().isoformat())
    e.add_argument("--pausa", type=float, default=0.35, help="segundos mínimos entre llamadas")
    r = sub.add_parser("arranque")
    r.add_argument("--pausa", type=float, default=0.35, help="segundos mínimos entre llamadas")
    r.add_argument("--tope", type=int, default=None, help="máximo de llamadas en esta corrida")
    sub.add_parser("estado")
    s = sub.add_parser("subir")
    s.add_argument("email")
    s.add_argument("--aplicar", action="store_true")
    s.add_argument("--solo-arranque", action="store_true",
                   help="sólo los contactos del arranque y sus eventos, con el manifiesto acotado")
    a = ap.parse_args(argv)
    al = Almacen(a.archivo)
    try:
        if a.cmd == "conectar":
            asyncio.run(conectar(al, a.direccion, a.esperar))
        elif a.cmd == "extraer":
            asyncio.run(extraer(al, a.entidades, date.fromisoformat(a.desde), date.fromisoformat(a.hasta), a.pausa))
        elif a.cmd == "arranque":
            asyncio.run(arranque(al, a.pausa, a.tope))
        elif a.cmd == "estado":
            estado(al)
        else:
            asyncio.run(subir(al, a.email, a.aplicar, a.solo_arranque))
    except ErrorConector as err:
        raise SystemExit(str(err))
    finally:
        al.cerrar()


if __name__ == "__main__":
    main()

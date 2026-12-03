"""Utilidades compartidas por las operaciones de Cecil."""
from __future__ import annotations

import asyncio

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from cecil_api.errores import ErrorCecil

ZONA = ZoneInfo("America/Mexico_City")
_ID_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_ID_TEXTO = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def uuid_valido(valor: Any, campo: str = "id") -> str:
    texto = str(valor or "").strip()
    if not _ID_UUID.match(texto):
        raise ErrorCecil(404, f"No existe ningún registro con ese {campo}.")
    return texto


def id_texto(valor: Any, campo: str = "id") -> str:
    """Los contactos usan ids de texto (no siempre UUID)."""
    texto = str(valor or "").strip()
    if not _ID_TEXTO.match(texto):
        raise ErrorCecil(404, f"No existe ningún registro con ese {campo}.")
    return texto


def busqueda(valor: Optional[str]) -> str:
    """Texto seguro para filtros ilike/or de PostgREST."""
    limpio = re.sub(r"[,()*%\\\"']", " ", str(valor or ""))
    return re.sub(r"\s+", " ", limpio).strip()[:80]


def fecha(valor: Optional[str], campo: str = "fecha") -> Optional[str]:
    if not valor:
        return None
    try:
        return date.fromisoformat(str(valor)[:10]).isoformat()
    except ValueError:
        raise ErrorCecil(400, f"{campo} debe tener el formato AAAA-MM-DD.")


def momento(valor: Optional[str], campo: str = "desde", *, fin: bool = False) -> Optional[str]:
    """Fecha o fecha-hora ISO → ISO en UTC. Una fecha sola es el inicio del día
    en México, o el final del día si `fin` (para límites "hasta")."""
    if not valor:
        return None
    texto = str(valor).strip()
    try:
        if len(texto) == 10:
            d = date.fromisoformat(texto)
            inicio = datetime(d.year, d.month, d.day, tzinfo=ZONA)
            if fin:
                inicio = inicio + timedelta(days=1) - timedelta(microseconds=1)
            return inicio.astimezone(timezone.utc).isoformat()
        dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZONA)
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        raise ErrorCecil(400, f"{campo} debe ser una fecha AAAA-MM-DD o fecha-hora ISO 8601.")


def fecha_hora_local(fecha_txt: Optional[str], hora_txt: Optional[str], *, hora_defecto: str = "09:00") -> Optional[str]:
    """'2026-12-05' + '17:30' (hora de México) → ISO UTC."""
    if not fecha_txt:
        return None
    try:
        y, m, d = (int(x) for x in str(fecha_txt)[:10].split("-"))
        hh, mi = (int(x) for x in str(hora_txt or hora_defecto).split(":")[:2])
        local = datetime(y, m, d, hh, mi, tzinfo=ZONA)
    except (ValueError, TypeError):
        raise ErrorCecil(400, "Usa fecha AAAA-MM-DD y hora HH:MM (hora de México).")
    return local.astimezone(timezone.utc).isoformat()


def solo(datos: dict, campos: set[str] | list[str] | tuple[str, ...]) -> dict:
    return {k: v for k, v in datos.items() if k in campos and v is not None}


def pagina(filas: list, limite: int, desplazamiento: int) -> dict:
    """Metadatos de paginación uniformes."""
    return {
        "cantidad": len(filas),
        "siguiente_desplazamiento": (desplazamiento + limite) if len(filas) >= limite else None,
    }


async def leer_todo(cliente: Any, tabla: str, params: dict, *, maximo: int = 10000, lote: int = 1000) -> list[dict]:
    """Lee en páginas (PostgREST corta en 1000 filas por respuesta).

    Si el cliente sabe contar, pide primero el total y trae las páginas en
    paralelo (de 6 en 6); si no, página tras página hasta la última incompleta.
    """
    params = {"order": "id.asc", **params}  # orden estable: ninguna fila se repite ni se pierde
    contar = getattr(cliente, "contar", None)
    if contar is not None:
        total = min(await contar(tabla, {k: v for k, v in params.items() if k not in ("select", "order")}), maximo)
        filas: list[dict] = []
        offsets = list(range(0, total, lote))
        for i in range(0, len(offsets), 6):
            partes = await asyncio.gather(*(
                cliente.leer(tabla, {**params, "limit": str(min(lote, total - o)), "offset": str(o)})
                for o in offsets[i:i + 6]))
            for parte in partes:
                filas.extend(parte)
        return filas[:maximo]
    filas = []
    while len(filas) < maximo:
        parte = await cliente.leer(tabla, {**params, "limit": str(min(lote, maximo - len(filas))), "offset": str(len(filas))})
        filas.extend(parte)
        if len(parte) < lote:
            break
    return filas

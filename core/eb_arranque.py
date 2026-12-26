"""Arranque mínimo de la migración: solo lo que hace falta para operar ya.

Baja los inmuebles publicados y los contactos Nuevo/Contactado/Activo, cada uno
con su descripción privada y sus notas, y el historial de esos inmuebles y esos
contactos. El barrido completo (tareas, eventos, operaciones, intereses,
conversaciones) se queda para después, con ``extraer``.

El conector corta como a las mil llamadas al día, así que cada paso se marca en
el almacén: si se corta a medias, la siguiente corrida retoma donde iba.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Awaitable, Callable, Optional

from core.eb_extractor import MAX_PAGINAS, Almacen, _dia

ESTATUS_ARRANQUE = ["Nuevo", "Contactado", "Activo"]
INMUEBLE_ACTIVO = "published"
POR_PAGINA = 20          # search_properties y search_contacts
POR_PAGINA_HIST = 50     # search_history
LOTE_PROPIEDAD = 5       # get_property acepta hasta 5 ids


class CupoAgotado(RuntimeError):
    """EasyBroker cerró el día. Lo que ya se bajó queda guardado."""


def _es_cupo(err: Exception) -> bool:
    return "daily limit" in str(err).lower()


def _lista(r: dict, *nombres: str) -> list:
    """La lista de resultados, que según la herramienta viene con otro nombre."""
    for n in nombres:
        v = r.get(n)
        if isinstance(v, list):
            return v
    for v in r.values():
        if isinstance(v, list) and (not v or isinstance(v[0], dict)):
            return v
    return []


def id_inmueble(p: dict) -> Optional[str]:
    for k in ("public_id", "id", "property_id"):
        if p.get(k):
            return str(p[k])
    return None


def _mitades(a: date, b: date) -> list[tuple[date, date]]:
    if a >= b:
        return [(a, b)]
    m = a + (b - a) // 2
    return [(a, m), (m + timedelta(days=1), b)]


class Arranque:
    def __init__(self, llamar: Callable[[str, dict], Awaitable[dict]], al: Almacen,
                 avisar: Callable[[str], None] = print, tope: int | None = None):
        self.llamar, self.al, self.avisar = llamar, al, avisar
        self.llamadas = 0
        self.tope = tope

    async def _ll(self, herramienta: str, args: dict) -> dict:
        if self.tope is not None and self.llamadas >= self.tope:
            raise CupoAgotado(f"tope local de {self.tope} llamadas alcanzado")
        self.llamadas += 1
        try:
            return await self.llamar(herramienta, args)
        except Exception as err:
            if _es_cupo(err):
                raise CupoAgotado(str(err)) from err
            raise

    def _total_hecho(self, clave: str) -> int:
        return self.al.db.execute("select total from hechas where clave=?", (clave,)).fetchone()[0]

    # ------------------------------------------------------------ inmuebles

    async def inmuebles(self, desde: date, hasta: date) -> int:
        total = await self._ventana_inmuebles(desde, hasta)
        self.al.manifiesto("inmueble", "total", total)
        self.avisar(f"  inmuebles publicados: {self.al.contar('inmueble')} de {total}")
        return total

    async def _ventana_inmuebles(self, a: date, b: date) -> int:
        args = {"status": INMUEBLE_ACTIVO, "date_type": "created", "from": _dia(a), "to": _dia(b)}
        clave = "inmueble|" + json.dumps(args, sort_keys=True, ensure_ascii=False)
        if self.al.hecha(clave):
            return self._total_hecho(clave)
        r = await self._ll("search_properties", {**args, "page": 1})
        total = r.get("total_count")
        regs = _lista(r, "properties", "content", "listings")
        if total is not None and total > POR_PAGINA * MAX_PAGINAS and a < b:
            suma = sum([await self._ventana_inmuebles(x, y) for x, y in _mitades(a, b)])
            if suma < total:
                self.al.faltante(clave, "inmueble", args, total, suma, "las mitades no suman la ventana")
            else:
                self.al.marcar(clave, total)
            return total
        for page in range(2, min(r.get("total_pages") or 1, MAX_PAGINAS) + 1):
            regs += _lista(await self._ll("search_properties", {**args, "page": page}),
                           "properties", "content", "listings")
        self._guardar_inmuebles(regs)
        esperado = total if total is not None else len(regs)
        if total is not None and len(regs) < total:
            self.al.faltante(clave, "inmueble", args, total, len(regs), "un día con más de lo que se puede paginar")
        else:
            self.al.marcar(clave, esperado)
        return esperado

    def _guardar_inmuebles(self, regs: list[dict]) -> None:
        self.al.guardar("inmueble", [(i, p) for p in regs if (i := id_inmueble(p))])
        self.al.db.commit()

    async def detalle_inmuebles(self) -> int:
        """get_property trae la descripción privada y las notas, de a cinco."""
        pend = [i for i, p in self.al.registros("inmueble") if not p.get("_detalle")]
        if pend:
            self.avisar(f"  detalle de {len(pend)} inmuebles (de a {LOTE_PROPIEDAD})")
        for k in range(0, len(pend), LOTE_PROPIEDAD):
            lote = pend[k:k + LOTE_PROPIEDAD]
            r = await self._ll("get_property", {"property_ids": lote})
            vinieron = _lista(r, "properties", "content") or ([r] if id_inmueble(r) else [])
            por_id = {i: d for d in vinieron if (i := id_inmueble(d))}
            for i in lote:
                base = self.al.payload("inmueble", i) or {}
                d = por_id.get(i)
                base.update(d or {})
                base["_detalle"] = bool(d)
                self.al.guardar("inmueble", [(i, base)])
            self.al.db.commit()
        return sum(1 for _i, p in self.al.registros("inmueble") if p.get("_detalle"))

    # ------------------------------------------------------------ contactos

    async def contactos(self) -> int:
        total = 0
        for s in ESTATUS_ARRANQUE:
            total += await self._ventana_contactos(s, date(2008, 1, 1), date.today())
        self.al.manifiesto("contacto", "arranque", total)
        self.avisar(f"  contactos {'/'.join(ESTATUS_ARRANQUE)}: {total} segun EasyBroker")
        return total

    async def _ventana_contactos(self, estatus: str, a: date, b: date) -> int:
        args = {"status": [estatus], "created_after": _dia(a), "created_before": _dia(b + timedelta(days=1))}
        clave = "contacto-arranque|" + json.dumps(args, sort_keys=True, ensure_ascii=False)
        if self.al.hecha(clave):
            return self._total_hecho(clave)
        r = await self._ll("search_contacts", {**args, "sort_by": "created_at-asc", "page": 1})
        total = r.get("total_count")
        regs = _lista(r, "contacts", "content")
        if total is not None and total > POR_PAGINA * MAX_PAGINAS and a < b:
            suma = sum([await self._ventana_contactos(estatus, x, y) for x, y in _mitades(a, b)])
            if suma < total:
                self.al.faltante(clave, "contacto", args, total, suma, "las mitades no suman la ventana")
            else:
                self.al.marcar(clave, total)
            return total
        for page in range(2, min(r.get("total_pages") or 1, MAX_PAGINAS) + 1):
            regs += _lista(await self._ll("search_contacts", {**args, "sort_by": "created_at-asc", "page": page}),
                           "contacts", "content")
        guardados = []
        for c in regs:
            if c.get("id") is None:
                continue
            i = str(c["id"])
            base = self.al.payload("contacto", i) or {}
            base.update(c)
            base["_arranque"] = True
            guardados.append((i, base))
        self.al.guardar("contacto", guardados)
        self.al.db.commit()
        esperado = total if total is not None else len(regs)
        if total is not None and len(regs) < total:
            self.al.faltante(clave, "contacto", args, total, len(regs), "un día con más de lo que se puede paginar")
        else:
            self.al.marcar(clave, esperado)
        return esperado

    def _del_arranque(self) -> list[str]:
        return [i for i, p in self.al.registros("contacto") if p.get("_arranque")]

    async def detalle_contactos(self) -> int:
        """get_contact trae las notas privadas, de uno en uno."""
        pend = [i for i in self._del_arranque()
                if not (self.al.payload("contacto", i) or {}).get("_detalle")]
        if pend:
            self.avisar(f"  detalle de {len(pend)} contactos")
        for i in pend:
            r = await self._ll("get_contact", {"contact_id": int(i)})
            base = self.al.payload("contacto", i) or {}
            base.update(r.get("contact") if isinstance(r.get("contact"), dict) else r)
            base["_detalle"] = True
            self.al.guardar("contacto", [(i, base)])
            self.al.db.commit()
        return len(pend)

    # ------------------------------------------------------------ historial

    async def historial(self, param: str, ids: list[str], etiqueta: str) -> int:
        """search_history filtrado por un contacto o un inmueble: ahí viven las notas."""
        pend = [i for i in ids if not self.al.hecha(f"historial-{param}|{i}")]
        if pend:
            self.avisar(f"  historial de {len(pend)} {etiqueta}")
        for i in pend:
            args = {param: int(i) if param == "contact_id" else i}
            r = await self._ll("search_history", {**args, "page": 1})
            evs = _lista(r, "events", "content")
            for page in range(2, min(r.get("total_pages") or 1, MAX_PAGINAS) + 1):
                evs += _lista(await self._ll("search_history", {**args, "page": page}), "events", "content")
            self.al.guardar("evento", [(str(e["id"]), e) for e in evs if e.get("id") is not None])
            self.al.db.commit()
            total = r.get("total_count")
            if total is not None and len(evs) < total:
                self.al.faltante(f"historial-{param}|{i}", "evento", args, total, len(evs),
                                 "historial con más de lo que se puede paginar")
            else:
                self.al.marcar(f"historial-{param}|{i}", total if total is not None else len(evs))
        return len(pend)

    # ------------------------------------------------------------ resumen

    def resumen(self) -> dict:
        man = self.al.manifiestos()
        arr = self._del_arranque()
        inm = list(self.al.registros("inmueble"))
        return {
            "inmueble": {"easybroker": man.get(("inmueble", "total")), "extraidos": len(inm),
                         "con_detalle": sum(1 for _i, p in inm if p.get("_detalle"))},
            "contacto": {"easybroker": man.get(("contacto", "arranque")), "extraidos": len(arr),
                         "con_detalle": sum(1 for i in arr
                                            if (self.al.payload("contacto", i) or {}).get("_detalle"))},
            "evento": {"extraidos": self.al.contar("evento")},
            "llamadas": self.llamadas,
        }

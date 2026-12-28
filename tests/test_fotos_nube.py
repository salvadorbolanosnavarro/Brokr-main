"""Copia de fotos ajenas a Cecil: reanudación, orden, ediciones a media copia,
fallas anotadas y que nada arranque sin permiso."""
from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import httpx

from core import database, fotos_nube as F
from core.config import settings
from core.eb_migracion_job import Db
from tests.test_eb_migracion_job import BaseFalsa

ORG, OTRA = "org-gn", "org-otra"
EB = "https://assets.easybroker.com/property_images/"
CECIL = (settings.supabase_url or "https://x.supabase.co") + "/storage/v1/object/public/fotos-propiedades/"
T0 = datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc)


def md5(s):
    return hashlib.md5(s.encode()).hexdigest()


class Base(BaseFalsa):
    """Las dos funciones de migracion-fotos-copia.sql, en memoria."""
    async def rpc(self, tabla, filas, **kw):
        if tabla == "fotos_copia_pendientes":
            det = {(d["propiedad_id"], d["huella"]): d for d in self.tabla("fotos_copia_detalle")}
            out = []
            for p in self.tabla("propiedades"):
                for f in dict.fromkeys(p["fotos"]):
                    d = det.get((p["id"], md5(f)), {})
                    if p["org_id"] == filas["p_org"] and f.startswith(("http", "data:image/")) and not f.startswith(CECIL) \
                            and not d.get("nueva") and d.get("intentos", 0) < 3:
                        out.append({"propiedad_id": p["id"], "huella": md5(f), "original": f, "intentos": d.get("intentos", 0)})
            return sorted(out, key=lambda x: x["intentos"])[:filas["p_limite"]]
        if tabla == "fotos_copia_aplicar":
            det = {(d["propiedad_id"], d["huella"]): d["nueva"] for d in self.tabla("fotos_copia_detalle")}
            for p in self.tabla("propiedades"):
                if p["org_id"] == filas["p_org"] and p["id"] in filas["p_ids"]:
                    p["fotos"] = [det.get((p["id"], md5(f))) or f for f in p["fotos"]]
            return []
        raise AssertionError(tabla)


class Fotos(unittest.TestCase):
    def setUp(self):
        self.db = Base()
        self.pedidas = []
        self.malas = set()
        for i in range(10):
            self.db.tabla("propiedades").append({"id": f"p{i}", "org_id": ORG, "fotos": [CECIL + f"ya{i}.jpg"] + [f"{EB}{i}/{k}.jpeg" for k in range(5)]})
        self.db.tabla("propiedades").append({"id": "ajena", "org_id": OTRA, "fotos": [EB + "ajena.jpeg"]})
        self.db.tabla("fotos_copia").append({"org_id": ORG, "estado": "en_curso"})

    @property
    def fila(self):
        return self.db.tabla("fotos_copia")[0]

    async def copiar(self, url, *, comprimir=None):
        self.pedidas.append(url)
        return None if url in self.malas else CECIL + md5(url) + ".jpg"

    def correr(self, copiar=None, ahora=T0):
        return asyncio.run(F.Copia(self.db, dict(self.fila), dueno=f"d{len(self.pedidas)}", copiar=copiar or self.copiar,
                                   pausa=0, ahora=lambda: ahora).correr())

    def fotos(self, i=0):
        return self.db.tabla("propiedades")[i]["fotos"]

    def test_copia_todo_en_orden_y_no_toca_lo_demas(self):
        self.assertEqual(self.correr(), "terminada")
        self.assertEqual(self.fotos(), [CECIL + "ya0.jpg"] + [CECIL + md5(f"{EB}0/{k}.jpeg") + ".jpg" for k in range(5)])
        self.assertEqual(len(self.pedidas), 50)
        self.assertEqual(self.fotos(10), [EB + "ajena.jpeg"])
        self.assertEqual({d["original"] for d in self.db.tabla("fotos_copia_detalle")}, set(self.pedidas))

    def test_reanuda_sin_repetir_tras_un_corte(self):
        async def corte(url, *, comprimir=None):
            if len(self.pedidas) >= 20:
                raise RuntimeError("reinicio")
            return await self.copiar(url)
        self.assertEqual(self.correr(corte), "fallo")
        self.assertEqual(self.fila["estado"], "en_curso")
        guardadas = {d["original"] for d in self.db.tabla("fotos_copia_detalle")}
        antes = len(self.pedidas)
        self.assertEqual(self.correr(), "terminada")
        self.assertFalse(guardadas & set(self.pedidas[antes:]))
        self.assertFalse([f for i in range(10) for f in self.fotos(i) if f.startswith(EB)])

    def test_respeta_lo_que_alguien_edita_a_media_copia(self):
        async def editar(url, *, comprimir=None):
            if not self.pedidas:   # borra una, reordena y agrega otra
                f = self.fotos()
                f.remove(f"{EB}0/1.jpeg")
                f.reverse()
                f.append(CECIL + "agregada.jpg")
            return await self.copiar(url)
        self.assertEqual(self.correr(editar), "terminada")
        self.assertEqual(self.fotos(), [CECIL + md5(f"{EB}0/{k}.jpeg") + ".jpg" for k in (4, 3, 2, 0)] + [CECIL + "ya0.jpg", CECIL + "agregada.jpg"])

    def test_las_que_no_se_pueden_quedan_anotadas_con_su_liga(self):
        self.malas = {f"{EB}3/2.jpeg"}
        self.assertEqual(self.correr(), "terminada")
        self.assertIn(f"{EB}3/2.jpeg", self.fotos(3))
        mala = [d for d in self.db.tabla("fotos_copia_detalle") if not d["nueva"]]
        self.assertEqual([(d["original"], d["intentos"]) for d in mala], [(f"{EB}3/2.jpeg", 3)])

    def test_si_se_cae_la_red_espera_y_no_culpa_a_las_fotos(self):
        async def nada(url, *, comprimir=None):
            return None
        self.assertEqual(self.correr(nada), "fallo")
        self.assertFalse(self.db.tabla("fotos_copia_detalle"))
        self.assertTrue(self.fila["espera_hasta"])

    def test_solo_corre_si_esta_en_curso_y_sin_otro_dueno(self):
        for estado in ("lista", "pausada", "terminada", "error"):
            self.fila["estado"] = estado
            self.assertEqual(self.correr(), "perdida")
        self.fila.update(estado="en_curso", lease_dueno="otro", lease_hasta=(T0 + timedelta(minutes=5)).isoformat())
        self.assertEqual(self.correr(), "perdida")
        self.assertFalse(self.pedidas)

    def test_pausar_detiene_en_el_siguiente_lote(self):
        async def pausar(url, *, comprimir=None):
            self.fila["estado"] = "pausada"
            return await self.copiar(url)
        self.assertEqual(self.correr(pausar), "perdida")
        self.assertEqual(len(self.pedidas), F.LOTE)
        self.assertEqual(self.fila["estado"], "pausada")
        self.assertIsNone(self.fila["lease_dueno"])

    def test_foto_pegada_en_el_registro_danada_no_rompe(self):
        self.assertIsNone(asyncio.run(F.copiar_foto("data:image/jpeg;base64,/9j/4AA")))
        self.assertIsNone(asyncio.run(F.copiar_foto("data:image/jpeg;base64")))

    def test_por_la_red_real_llama_las_funciones_del_sql(self):
        """Con el Db de verdad y sólo el transporte sustituido: direcciones y formas de PostgREST."""
        vistas, lotes = [], [[{"propiedad_id": "p1", "huella": "h", "original": EB + "a.jpg", "intentos": 0}], []]

        def servidor(req: httpx.Request) -> httpx.Response:
            ruta = req.url.path.removeprefix("/rest/v1/")
            vistas.append(f"{req.method} {ruta}")
            if ruta == "rpc/fotos_copia_pendientes":
                return httpx.Response(200, json=lotes.pop(0))
            if ruta == "rpc/fotos_copia_aplicar":
                return httpx.Response(200, json=1)
            if req.method == "GET":
                return httpx.Response(200, json=[])
            if req.method == "PATCH":
                return httpx.Response(200, json=[{"org_id": ORG}])
            return httpx.Response(201)
        real = httpx.AsyncClient
        ajustes = dataclasses.replace(settings, supabase_url="https://x.supabase.co", supabase_service_key="k", supabase_anon_key="k")
        with mock.patch.object(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(servidor), **kw)), \
                mock.patch.object(database, "settings", ajustes), mock.patch.object(F, "settings", ajustes):
            r = asyncio.run(F.Copia(Db(), {"org_id": ORG}, dueno="d", copiar=self.copiar, pausa=0).correr())
        self.assertEqual(r, "terminada", vistas)
        self.assertEqual([v for v in vistas if "PATCH" not in v], [
            "GET fotos_copia_detalle", "POST rpc/fotos_copia_pendientes", "POST fotos_copia_detalle",
            "POST rpc/fotos_copia_aplicar", "POST rpc/fotos_copia_pendientes"])


if __name__ == "__main__":
    unittest.main()

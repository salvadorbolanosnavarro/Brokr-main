"""guardar_contactos: 1 a 1 con EasyBroker, adopta lo que ya estaba en Cecil,
idempotente, y sigue funcionando en una base sin las columnas nuevas."""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

import httpx

import routers.easybroker_contact_import as CI

MAPA = {"por_email": {"marketing@gruponavarro.mx": "u-salva"}, "por_nombre": {}, "_nrm": lambda t: str(t or "").lower()}


class Base:
    def __init__(self, filas=None, sin_columnas=False):
        self.filas = list(filas or [])
        self.sin_columnas = sin_columnas

    def _rechazar(self, fila):
        if self.sin_columnas and any(k in fila for k in ("eb_id", "eb_estatus")):
            resp = httpx.Response(400, text='{"code":"PGRST204","message":"Could not find the \'eb_id\' column"}',
                                  request=httpx.Request("POST", "https://sb/x"))
            raise httpx.HTTPStatusError("400", request=resp.request, response=resp)

    async def post(self, tabla, fila, **k):
        self._rechazar(fila)
        self.filas.append(dict(fila))
        return []

    async def patch(self, tabla, params, fila, **k):
        self._rechazar(fila)
        cid = params["id"][3:]
        for f in self.filas:
            if f["id"] == cid:
                f.update(fila)
        return []


def correr(base, detalles, indice=None):
    indice = indice or CI.IndiceContactos(base.filas)
    with mock.patch.object(CI, "post_rows", base.post), mock.patch.object(CI, "patch_rows", base.patch):
        return asyncio.run(CI.guardar_contactos(detalles, indice=indice, org_id="o1", user_id="u-yo",
                                                mapa_agentes=MAPA)), indice


DET = [{"id": 1, "full_name": "Ana", "status": "Nuevo", "phones": [{"phone": "443 111 2222"}],
        "agent": {"email": "marketing@gruponavarro.mx"}, "created_at": "2025-01-01T00:00:00-06:00"},
       {"id": 2, "full_name": "Ana (otro registro)", "status": "Activo", "phones": [{"phone": "+524431112222"}]}]


class Guardar(unittest.TestCase):
    def test_uno_a_uno_aunque_compartan_telefono(self):
        base = Base()
        conteo, indice = correr(base, DET)
        self.assertEqual(conteo["importados"], 2)
        self.assertEqual(sorted(f["eb_id"] for f in base.filas), ["1", "2"])
        ana = next(f for f in base.filas if f["eb_id"] == "1")
        self.assertEqual((ana["asignado_a"], ana["user_id"], ana["estatus"], ana["created_at"]),
                         ("u-salva", "u-salva", "nuevo", "2025-01-01T00:00:00-06:00"))
        # Segunda vuelta: nada nuevo.
        conteo2, _ = correr(base, DET, indice)
        self.assertEqual((conteo2["importados"], len(base.filas)), (0, 2))

    def test_adopta_el_contacto_que_ya_estaba_sin_eb_id(self):
        base = Base([{"id": "c-viejo", "telefono": "4431112222", "nombre": "Ana Cecil", "tipo": "otro", "estatus": "activo"}])
        conteo, _ = correr(base, DET[:1])
        self.assertEqual((conteo["importados"], conteo["actualizados"]), (0, 1))
        viejo = base.filas[0]
        self.assertEqual((viejo["eb_id"], viejo["nombre"], viejo["estatus"]), ("1", "Ana Cecil", "activo"))

    def test_base_sin_columnas_nuevas_guarda_igual(self):
        base = Base(sin_columnas=True)
        conteo, _ = correr(base, DET[:1])
        self.assertEqual((conteo["importados"], conteo["errores"]), (1, 0))
        self.assertNotIn("eb_id", base.filas[0])


if __name__ == "__main__":
    unittest.main()

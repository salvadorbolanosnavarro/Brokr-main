"""Assign each WhatsApp chat to a team member."""
from __future__ import annotations

import asyncio
import unittest

from fastapi import HTTPException

from routers.whatsapp_asignacion import asignar_core, avisar_asignado, ids_con_asignado
from routers.whatsapp_inbox_read import wa2_conversaciones_list_core
from routers.whatsapp_utils import in_filter

DUENO, ANA, BETO, EXTRANO = "u-dueno", "u-ana", "u-beto", "u-extrano"


class _Db:
    def __init__(self, conv):
        self.conv = conv
        self.patches, self.pushes, self.notas = [], [], []

    async def sb_get(self, tabla, params):
        if tabla == "wa2_conversaciones":
            if "asignado_a" in params:
                quien = params["asignado_a"].split(".", 1)[1]
                return [self.conv] if self.conv.get("asignado_a") == quien else []
            permitidos = params.get("user_id", "")
            if "user_id" in params and self.conv["user_id"] not in permitidos:
                return []
            return [self.conv]
        if tabla == "organizacion_miembros":
            return [{"user_id": DUENO}, {"user_id": ANA}, {"user_id": BETO}]
        if tabla == "usuarios":
            return [{"id": DUENO, "nombre": "Chava"}, {"id": ANA, "nombre": "Ana"}, {"id": BETO, "nombre": "Beto"}]
        if tabla == "wa2_contactos":
            return [{"nombre": "Lorena Flores"}]
        return []

    async def sb_patch(self, tabla, filtro, datos):
        self.patches.append(datos)
        self.conv.update(datos)
        return [datos]

    async def push(self, user_id, titulo, cuerpo, datos=None):
        self.pushes.append((user_id, titulo))

    async def nota(self, *a):
        self.notas.append(a[-1])


async def _org(user_id):
    return {"org_id": "org1"}


def _visibles_de(user_id):
    async def f(u):
        return [DUENO, ANA, BETO] if u == DUENO else [u]   # el dueño es admin; los demás ven lo suyo
    return f


class _Req:
    pass


def _asignar(db, quien, a):
    async def require(_):
        return quien
    return asyncio.run(asignar_core(
        "conv1", a, _Req(), _require_user=require, _ids_visibles=_visibles_de(quien), sb_get=db.sb_get,
        sb_patch=db.sb_patch, _in_filter=in_filter, HTTPException=HTTPException, get_org_context=_org,
        enviar_push=db.push, _guardar_nota_sistema=db.nota))


class Asignar(unittest.TestCase):
    def test_el_dueno_asigna_a_ana_y_ana_recibe_aviso(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "contacto_id": "c1", "asignado_a": None})
        r = _asignar(db, DUENO, ANA)
        self.assertEqual(r["asignado_a"], ANA)
        self.assertEqual(db.conv["asignado_a"], ANA)
        self.assertEqual(db.conv["asignado_por"], DUENO)
        self.assertEqual(db.pushes, [(ANA, "Te asignaron un chat")])
        self.assertEqual(db.notas, ["📌 Chava le asignó este chat a Ana."])

    def test_ana_ya_asignada_se_lo_pasa_a_beto(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "contacto_id": "c1", "asignado_a": ANA})
        _asignar(db, ANA, BETO)
        self.assertEqual(db.conv["asignado_a"], BETO)

    def test_alguien_sin_acceso_no_puede(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "contacto_id": "c1", "asignado_a": None})
        with self.assertRaises(HTTPException) as ctx:
            _asignar(db, BETO, BETO)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_solo_a_gente_del_equipo(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "contacto_id": "c1", "asignado_a": None})
        with self.assertRaises(HTTPException) as ctx:
            _asignar(db, DUENO, EXTRANO)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_quitar_asignacion(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "contacto_id": "c1", "asignado_a": ANA})
        _asignar(db, DUENO, None)
        self.assertIsNone(db.conv["asignado_a"])
        self.assertEqual(db.notas, ["📌 Chava dejó este chat sin asignar."])


class Visibilidad(unittest.TestCase):
    def test_la_asignada_ve_el_chat_del_numero_del_dueno(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "asignado_a": ANA})
        ids = asyncio.run(ids_con_asignado(ANA, "conv1", _ids_visibles=_visibles_de(ANA), sb_get=db.sb_get))
        self.assertEqual(set(ids), {ANA, DUENO})

    def test_otro_miembro_no(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "asignado_a": ANA})
        ids = asyncio.run(ids_con_asignado(BETO, "conv1", _ids_visibles=_visibles_de(BETO), sb_get=db.sb_get))
        self.assertEqual(ids, [BETO])

    def test_la_lista_de_ana_incluye_su_chat_asignado(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "asignado_a": ANA, "last_message_at": "2026-12-03"})

        async def require(_):
            return ANA
        r = asyncio.run(wa2_conversaciones_list_core(_Req(), None, _require_user=require,
                                                     _ids_visibles=_visibles_de(ANA), _in_filter=in_filter,
                                                     sb_get=db.sb_get, log=None))
        self.assertEqual([c["id"] for c in r["conversaciones"]], ["conv1"])

    def test_mensaje_nuevo_avisa_a_la_asignada(self):
        db = _Db({"id": "conv1", "user_id": DUENO, "asignado_a": ANA})
        asyncio.run(avisar_asignado({"conversacion_id": "conv1", "texto": "Hola"}, DUENO, "Lorena",
                                    sb_get=db.sb_get, enviar_push=db.push))
        self.assertEqual(db.pushes, [(ANA, "Lorena")])


if __name__ == "__main__":
    unittest.main()

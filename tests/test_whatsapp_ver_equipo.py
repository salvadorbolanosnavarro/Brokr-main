"""Agents with ver_whatsapp_equipo see every team number's chats."""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

import routers.whatsapp_access as acc

ORG = "org-1"
DUENO, ANA = "u-dueno", "u-ana"


def _ctx(rol, permisos=None):
    return {"org_id": ORG, "rol_org": rol, "permisos": permisos or {}, "activo": True}


async def _miembros(tabla, params):
    return [{"user_id": DUENO}, {"user_id": ANA}]


class VerWhatsappEquipoTests(unittest.TestCase):
    def _run(self, ctx):
        async def _get_ctx(_uid):
            return ctx
        with mock.patch.object(acc, "get_org_context", _get_ctx), mock.patch.object(acc, "sb_get", _miembros):
            return sorted(asyncio.run(acc._ids_chats(ANA)))

    def test_agente_sin_permiso_solo_ve_lo_suyo(self):
        self.assertEqual(self._run(_ctx("agente")), [ANA])

    def test_agente_con_permiso_ve_todo_el_equipo(self):
        self.assertEqual(self._run(_ctx("agente", {"ver_whatsapp_equipo": True})), sorted([ANA, DUENO]))

    def test_admin_ve_todo_el_equipo(self):
        self.assertEqual(self._run(_ctx("admin")), sorted([ANA, DUENO]))

    def test_permiso_no_abre_ajustes_del_numero(self):
        ctx = _ctx("agente", {"ver_whatsapp_equipo": True})
        async def _get_ctx(_uid):
            return ctx
        with mock.patch.object(acc, "get_org_context", _get_ctx), mock.patch.object(acc, "sb_get", _miembros):
            self.assertEqual(asyncio.run(acc._ids_visibles(ANA)), [ANA])


if __name__ == "__main__":
    unittest.main()

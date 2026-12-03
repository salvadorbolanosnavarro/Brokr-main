"""Seguimiento automático: la IA le vuelve a escribir a quien dejó de contestar."""
from __future__ import annotations

import asyncio
import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from routers.whatsapp_policy import _ia_decide
from routers.whatsapp_seguimiento import config_de, hora_de_mandar, revisar_seguimientos, toca_seguimiento
from routers.whatsapp_utils import in_filter

AHORA = datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc)
CFG = {"activo": True, "horas": 4, "max": 1}


def hace(h):
    return (AHORA - timedelta(hours=h)).isoformat()


def msgs(*pares):
    """pares del más nuevo al más viejo: (direction, sender, horas_atras)."""
    return [{"direction": d, "sender": s, "created_at": hace(h), "body": f"{s} {h}"} for d, s, h in pares]


class Reglas(unittest.TestCase):
    def test_cliente_no_contesto_y_pasaron_las_horas(self):
        conv = {"last_inbound_at": hace(6)}
        self.assertEqual(toca_seguimiento(conv, msgs(("out", "ia", 5), ("in", "prospecto", 6)), CFG, AHORA), 0)

    def test_aun_no_pasan_las_horas(self):
        conv = {"last_inbound_at": hace(3)}
        self.assertIsNone(toca_seguimiento(conv, msgs(("out", "ia", 2), ("in", "prospecto", 3)), CFG, AHORA))

    def test_el_cliente_escribio_al_ultimo(self):
        conv = {"last_inbound_at": hace(5)}
        self.assertIsNone(toca_seguimiento(conv, msgs(("in", "prospecto", 5), ("out", "ia", 6)), CFG, AHORA))

    def test_fuera_de_las_24_horas_gratis_nunca(self):
        conv = {"last_inbound_at": hace(23.5)}
        self.assertIsNone(toca_seguimiento(conv, msgs(("out", "ia", 20), ("in", "prospecto", 23.5)), CFG, AHORA))

    def test_sin_mensaje_del_cliente_nunca(self):
        self.assertIsNone(toca_seguimiento({}, msgs(("out", "agente", 8)), CFG, AHORA))

    def test_las_notas_internas_no_cuentan(self):
        conv = {"last_inbound_at": hace(6)}
        m = msgs(("out", "sistema", 1), ("out", "ia", 5), ("in", "prospecto", 6))
        self.assertEqual(toca_seguimiento(conv, m, CFG, AHORA), 0)

    def test_tope_de_seguimientos_por_silencio(self):
        conv = {"last_inbound_at": hace(12), "seguimientos_enviados": 1, "seguimiento_ultimo_at": hace(6)}
        m = msgs(("out", "ia", 6), ("out", "ia", 11), ("in", "prospecto", 12))
        self.assertIsNone(toca_seguimiento(conv, m, CFG, AHORA))
        self.assertEqual(toca_seguimiento(conv, m, dict(CFG, max=2), AHORA), 1)

    def test_si_el_cliente_contesta_el_conteo_vuelve_a_cero(self):
        conv = {"last_inbound_at": hace(6), "seguimientos_enviados": 1, "seguimiento_ultimo_at": hace(30)}
        self.assertEqual(toca_seguimiento(conv, msgs(("out", "ia", 5), ("in", "prospecto", 6)), CFG, AHORA), 0)

    def test_horario_y_configuracion(self):
        self.assertTrue(hora_de_mandar(datetime(2026, 1, 1, 9, 0)))
        self.assertFalse(hora_de_mandar(datetime(2026, 1, 1, 20, 0)))
        self.assertFalse(hora_de_mandar(datetime(2026, 1, 1, 7, 59)))
        self.assertEqual(config_de({}), {"activo": False, "horas": 4, "max": 1})
        self.assertEqual(config_de({"seguimiento_activo": True, "seguimiento_horas": 99, "seguimiento_max": 5}),
                         {"activo": True, "horas": 4, "max": 2})


class _Db:
    def __init__(self, conv, contacto, mensajes, entren):
        self.conv, self.contacto, self.mensajes, self.entren = conv, contacto, mensajes, entren
        self.patches, self.enviados, self.guardados = [], [], []

    async def sb_get(self, tabla, params):
        if tabla == "wa2_entrenamiento":
            return [{"user_id": "u1"}] if self.entren.get("seguimiento_activo") else []
        if tabla == "wa2_numeros":
            return [{"id": "n1", "user_id": "u1", "ia_enabled": True}]
        if tabla == "wa2_conversaciones":
            return [self.conv]
        if tabla == "wa2_mensajes":
            return self.mensajes
        if tabla == "wa2_contactos":
            return [self.contacto]
        return []

    async def sb_patch(self, tabla, filtro, datos):
        self.patches.append(datos)
        self.conv.update(datos)
        return [datos]


def _correr(db, *, hora_local=12, flujo=None):
    @asynccontextmanager
    async def lock(_):
        yield

    async def entren(*_):
        return db.entren

    async def responde(history, contexto, agente, e, user_id=None):
        db.history = history
        return {"reply": "¿Pudiste ver las opciones que te mandé?"}

    async def perfil(_):
        return {"nombre": "Chava", "zona": "Querétaro"}

    async def enviar(numero, wa_id, texto):
        db.enviados.append((wa_id, texto))
        return "wamid.1"

    async def guardar(*a):
        db.guardados.append(a)

    async def estado(_):
        return flujo

    class _Log:
        def warning(self, *a): raise AssertionError(a)

    return asyncio.run(revisar_seguimientos(
        sb_get=db.sb_get, sb_patch=db.sb_patch, _in_filter=in_filter, _entrenamiento_de=entren,
        _ia_decide=_ia_decide, _en_horario=lambda e: True,
        _hora_local=lambda z: datetime(2026, 12, 3, hora_local, 0), recepcion2_responde=responde,
        _perfil_agente=perfil, _wa_send_text=enviar, _guardar_mensaje=guardar, _flujo_estado_de=estado,
        _lock_conv=lock, log=_Log(), ahora=AHORA))


def _escenario(**conv):
    base = {"id": "conv1", "contacto_id": "c1", "numero_id": "n1", "last_inbound_at": hace(6), "ia_modo": "auto"}
    base.update(conv)
    return _Db(base, {"id": "c1", "wa_id": "5214431112233", "nombre": "Lorena"},
               msgs(("out", "ia", 5), ("in", "prospecto", 6)),
               {"seguimiento_activo": True, "seguimiento_horas": 4, "seguimiento_max": 1, "activo": True})


class Ciclo(unittest.TestCase):
    def test_manda_un_seguimiento_y_lo_anota(self):
        db = _escenario()
        self.assertEqual(_correr(db), 1)
        self.assertEqual(db.enviados, [("5214431112233", "¿Pudiste ver las opciones que te mandé?")])
        self.assertEqual(db.guardados[0][4:6], ("out", "ia"))
        self.assertEqual(db.conv["seguimientos_enviados"], 1)
        self.assertEqual(db.history[-1]["role"], "user")
        self.assertIn("NO lo escribió el prospecto", db.history[-1]["content"])
        # La siguiente vuelta ya no vuelve a escribir (tope de 1 por silencio).
        db.mensajes = msgs(("out", "ia", 0), ("out", "ia", 5), ("in", "prospecto", 6))
        self.assertEqual(_correr(db), 0)

    def test_apagado_no_manda_nada(self):
        db = _escenario()
        db.entren["seguimiento_activo"] = False
        self.assertEqual(_correr(db), 0)
        self.assertEqual(db.enviados, [])

    def test_de_noche_no_manda(self):
        db = _escenario()
        self.assertEqual(_correr(db, hora_local=22), 0)

    def test_chat_con_ia_apagada_no(self):
        db = _escenario(ia_modo="off")
        self.assertEqual(_correr(db), 0)

    def test_quien_se_dio_de_baja_no(self):
        db = _escenario()
        db.contacto["opt_out"] = True
        self.assertEqual(_correr(db), 0)

    def test_flujo_esperando_respuesta_no(self):
        db = _escenario()
        self.assertEqual(_correr(db, flujo={"paso": 2}), 0)


if __name__ == "__main__":
    unittest.main()

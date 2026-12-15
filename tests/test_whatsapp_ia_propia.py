"""IA propia: el usuario conecta su Claude o ChatGPT y la IA de su WhatsApp usa esa cuenta."""
from __future__ import annotations

import asyncio
import json
import unittest

from fastapi import HTTPException

from routers.whatsapp_brain import _recepcion2_responde_core
from routers.whatsapp_ia_propia import (
    IaPropiaReq, elegir_modelo, es_falla_de_llave, ia_propia_put_core, llave_de,
)
from routers.whatsapp_training import (
    TRAINING_DEFAULTS, _calificacion_para_prompt, _conocimiento_para_prompt, _reglas_para_prompt,
)

RESPUESTA = {"reply": "Claro, te paso opciones.", "temperatura": "Tibio", "accion": None}


class _Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data
        self.text = json.dumps(data)

    def json(self):
        return self._data


class _Httpx:
    """Simula a Anthropic y OpenAI; guarda cada llamada."""
    def __init__(self, guion):
        self.guion, self.llamadas = list(guion), []
        dueno = self

        class AsyncClient:
            def __init__(self, timeout=None): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

            async def post(self, url, headers=None, json=None):
                dueno.llamadas.append((url, headers, json))
                return dueno.guion.pop(0)

            async def get(self, url, headers=None):
                dueno.llamadas.append((url, headers, None))
                return dueno.guion.pop(0)
        self.AsyncClient = AsyncClient


def _anthropic_ok():
    return _Resp(200, {"content": [{"type": "text", "text": json.dumps(RESPUESTA)}]})


def _openai_ok():
    return _Resp(200, {"choices": [{"message": {"content": json.dumps(RESPUESTA)}}]})


class _Log:
    def error(self, *a): pass
    def warning(self, *a): pass


async def _nada(*a, **k):
    return None


def _cerebro(httpx, llave=None, on_falla=None):
    return asyncio.run(_recepcion2_responde_core(
        [{"role": "user", "content": "Busco casa"}], "ctx", {"nombre": "Chava"}, dict(TRAINING_DEFAULTS),
        TRAINING_DEFAULTS=TRAINING_DEFAULTS, _fmt_fecha_larga=lambda d: "hoy", _hora_local=lambda z: None,
        _calificacion_para_prompt=_calificacion_para_prompt, _reglas_para_prompt=_reglas_para_prompt,
        _conocimiento_para_prompt=_conocimiento_para_prompt, httpx=httpx,
        asyncio=type("A", (), {"sleep": staticmethod(_nada)}), json=json,
        ANTHROPIC_BASE="https://api.anthropic.com/v1", ANTHROPIC_API_KEY="sk-broquer", WA2_MODEL="claude-x",
        log=_Log(), llave=llave, on_llave_falla=on_falla))


class Cerebro(unittest.TestCase):
    def test_sin_llave_propia_usa_la_de_broquer(self):
        h = _Httpx([_anthropic_ok()])
        self.assertEqual(_cerebro(h)["reply"], RESPUESTA["reply"])
        self.assertEqual(h.llamadas[0][1]["x-api-key"], "sk-broquer")

    def test_con_chatgpt_propio_le_habla_a_openai_con_su_llave(self):
        h = _Httpx([_openai_ok()])
        r = _cerebro(h, llave={"user_id": "u1", "proveedor": "openai", "llave": "sk-suya", "modelo": "gpt-5-mini"})
        self.assertEqual(r["reply"], RESPUESTA["reply"])
        url, headers, cuerpo = h.llamadas[0]
        self.assertIn("api.openai.com", url)
        self.assertEqual(headers["Authorization"], "Bearer sk-suya")
        self.assertEqual(cuerpo["model"], "gpt-5-mini")
        self.assertEqual(cuerpo["messages"][0]["role"], "system")

    def test_con_claude_propio_usa_su_llave(self):
        h = _Httpx([_anthropic_ok()])
        _cerebro(h, llave={"user_id": "u1", "proveedor": "anthropic", "llave": "sk-ant-suya", "modelo": "claude-y"})
        self.assertEqual(h.llamadas[0][1]["x-api-key"], "sk-ant-suya")
        self.assertEqual(h.llamadas[0][2]["model"], "claude-y")

    def test_si_su_llave_falla_no_contesta_el_servidor_y_se_avisa(self):
        avisos = []

        async def falla(cfg, status, err):
            avisos.append((cfg["user_id"], status))
        h = _Httpx([_Resp(429, {"error": {"code": "insufficient_quota"}}), _anthropic_ok()])
        r = _cerebro(h, llave={"user_id": "u1", "proveedor": "openai", "llave": "sk-suya", "modelo": "gpt-5-mini"},
                     on_falla=falla)
        self.assertTrue(r["_falla_tecnica"])
        self.assertIn("sin saldo", r["_falla_llave_propia"])
        self.assertEqual(avisos, [("u1", 429)])
        self.assertEqual(len(h.llamadas), 1)   # nunca se llamó con la llave del servidor

    def test_saturacion_pasajera_no_cuenta_como_llave_mala(self):
        self.assertFalse(es_falla_de_llave(529, "overloaded"))
        self.assertFalse(es_falla_de_llave(429, "rate limit reached"))
        self.assertTrue(es_falla_de_llave(401, ""))
        self.assertTrue(es_falla_de_llave(400, "Your credit balance is too low"))


class Modelos(unittest.TestCase):
    def test_elegir_modelo(self):
        self.assertEqual(elegir_modelo("openai", ["gpt-4o", "gpt-5-mini", "dall-e-3"]), "gpt-5-mini")
        self.assertEqual(elegir_modelo("anthropic", ["claude-haiku-9", "claude-sonnet-9"], "claude-x"),
                         "claude-sonnet-9")
        self.assertEqual(elegir_modelo("anthropic", ["claude-x", "claude-sonnet-9"], "claude-x"), "claude-x")
        self.assertIsNone(elegir_modelo("openai", ["dall-e-3", "whisper-1"]))


class _Db:
    def __init__(self):
        self.filas = {}

    async def sb_get(self, tabla, params):
        u = params["user_id"].split(".", 1)[1]
        return [self.filas[u]] if u in self.filas else []

    async def sb_post(self, tabla, fila):
        self.filas[fila["user_id"]] = fila
        return [fila]

    async def sb_patch(self, tabla, filtro, datos):
        u = filtro["user_id"].split(".", 1)[1]
        self.filas[u].update(datos)
        return [datos]


def _guardar(db, httpx, proveedor, llave):
    async def require(_):
        return "u1"
    return asyncio.run(ia_propia_put_core(IaPropiaReq(proveedor=proveedor, llave=llave), None,
                                          _require_user=require, sb_get=db.sb_get, sb_patch=db.sb_patch,
                                          sb_post=db.sb_post, httpx=httpx, WA2_MODEL="claude-x"))


class Configuracion(unittest.TestCase):
    def test_guardar_prueba_la_llave_y_nunca_la_devuelve_completa(self):
        db = _Db()
        llave = "sk-proj-" + "a" * 40 + "WXYZ"
        r = _guardar(db, _Httpx([_Resp(200, {"data": [{"id": "gpt-5-mini"}, {"id": "gpt-4o"}]})]), "openai", llave)
        self.assertEqual(r, {"conectada": True, "proveedor": "openai", "nombre": "ChatGPT", "modelo": "gpt-5-mini",
                             "valida": True, "error": None, "termina_en": "WXYZ"})
        self.assertNotIn(llave, json.dumps(r))
        usable = asyncio.run(llave_de("u1", sb_get=db.sb_get))
        self.assertEqual((usable["proveedor"], usable["llave"], usable["modelo"]), ("openai", llave, "gpt-5-mini"))

    def test_llave_rechazada_no_se_guarda(self):
        db = _Db()
        with self.assertRaises(HTTPException) as ctx:
            _guardar(db, _Httpx([_Resp(401, {"error": "invalid"})]), "anthropic", "sk-ant-" + "b" * 40)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("no es válida", ctx.exception.detail)
        self.assertEqual(db.filas, {})

    def test_llave_marcada_como_mala_ya_no_se_usa(self):
        db = _Db()
        db.filas["u1"] = {"user_id": "u1", "proveedor": "openai", "llave": "sk-x" * 10, "modelo": "gpt-5",
                          "valida": False}
        self.assertIsNone(asyncio.run(llave_de("u1", sb_get=db.sb_get)))
        self.assertIsNone(asyncio.run(llave_de(None, sb_get=db.sb_get)))


if __name__ == "__main__":
    unittest.main()

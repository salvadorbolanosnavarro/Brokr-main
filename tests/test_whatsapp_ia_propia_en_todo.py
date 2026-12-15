"""Toda la IA de WhatsApp usa la cuenta propia del usuario (Claude o ChatGPT).

- Fotos entrantes, alta de colegas y modo asesor: solo con la llave del
  usuario; sin llave se guarda todo sin analizar y sin error.
- Recepción: si la llave del usuario falla (o ya estaba rota) NO se contesta
  con la llave del servidor; se avisa y el chat pasa a manual.
- Lo que sí se gasta con la llave del servidor queda en usage_logs.
"""
from __future__ import annotations

import asyncio
import json
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.whatsapp_alta_colegas as ac
import routers.whatsapp_ia_propia as iap
from routers.whatsapp_advisor_brain import NO_PUDE, _broq_asesor_core
from routers.whatsapp_cloud_runtime import _describir_imagen_core, _transcribir_audio_core
from routers.whatsapp_webhook_messages import texto_de_foto
from tests.test_whatsapp_ia_propia import RESPUESTA, _anthropic_ok, _cerebro, _Httpx, _Resp
from tests.test_whatsapp_nombre_contacto import _Mundo as _MundoProspecto

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = {"user_id": "u1", "proveedor": "anthropic", "llave": "sk-ant-suya", "modelo": "claude-y"}
CHATGPT = {"user_id": "u1", "proveedor": "openai", "llave": "sk-suya", "modelo": "gpt-5-mini"}
FOTO = b"\xff\xd8\xff" + b"0" * 100


class _Log:
    def warning(self, *a, **k): pass
    info = error = exception = warning


def _claude_texto(texto, usage=None):
    d = {"content": [{"type": "text", "text": texto}], "stop_reason": "end_turn"}
    if usage:
        d["usage"] = usage
    return _Resp(200, d)


def _chatgpt_texto(texto):
    return _Resp(200, {"choices": [{"message": {"content": texto}}]})


def _run(coro):
    return asyncio.run(coro)


# ── 1. Fotos entrantes ──────────────────────────────────────────────────────
class FotosEntrantes(unittest.TestCase):
    def _describir(self, httpx, llave, on_falla=None):
        return _run(_describir_imagen_core(FOTO, "image/jpeg", llave=llave, httpx=httpx, log=_Log(),
                                           on_llave_falla=on_falla))

    def test_sin_llave_no_se_analiza_ni_se_llama_a_nadie(self):
        h = _Httpx([])
        self.assertIsNone(self._describir(h, None))
        self.assertEqual(h.llamadas, [])

    def test_con_claude_usa_la_llave_del_usuario(self):
        h = _Httpx([_claude_texto("Fachada de una casa de dos pisos.")])
        self.assertEqual(self._describir(h, CLAUDE), "Fachada de una casa de dos pisos.")
        url, headers, cuerpo = h.llamadas[0]
        self.assertIn("api.anthropic.com", url)
        self.assertEqual(headers["x-api-key"], "sk-ant-suya")
        self.assertEqual(cuerpo["model"], "claude-y")
        self.assertEqual(cuerpo["messages"][0]["content"][0]["type"], "image")

    def test_con_chatgpt_manda_la_foto_como_imagen_de_openai(self):
        h = _Httpx([_chatgpt_texto("Captura de un anuncio: $2,500,000.")])
        self.assertEqual(self._describir(h, CHATGPT), "Captura de un anuncio: $2,500,000.")
        url, headers, cuerpo = h.llamadas[0]
        self.assertIn("api.openai.com", url)
        self.assertEqual(headers["Authorization"], "Bearer sk-suya")
        imagen = cuerpo["messages"][0]["content"][0]
        self.assertEqual(imagen["type"], "image_url")
        self.assertTrue(imagen["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        # Los modelos de razonamiento necesitan margen para no regresar vacío.
        self.assertGreaterEqual(cuerpo["max_completion_tokens"], iap.MIN_TOKENS_OPENAI)

    def test_si_la_llave_falla_se_avisa_y_no_se_usa_otra(self):
        avisos = []

        async def falla(cfg, status, err):
            avisos.append(status)
        h = _Httpx([_Resp(401, {"error": "invalid x-api-key"})])
        self.assertEqual(self._describir(h, CLAUDE, falla), "")
        self.assertEqual(avisos, [401])
        self.assertEqual(len(h.llamadas), 1)

    def test_texto_de_la_foto_en_la_bandeja(self):
        self.assertEqual(texto_de_foto("", None), "[foto]")
        self.assertEqual(texto_de_foto("Mira esta", None), "[foto] Mira esta")
        self.assertEqual(texto_de_foto("", ""), "[foto que no se pudo leer]")
        self.assertEqual(texto_de_foto("Mira", "Una casa"), "[foto] Mira Una casa")

    def test_webhook_sin_llave_guarda_la_foto_sin_analizar(self):
        """Ruta de whatsapp_media_ai (bandeja nueva): sin llave, sin error y sin llamadas."""
        import routers.whatsapp_media_ai as media
        import routers.whatsapp_webhook_messages as wm
        h = _Httpx([])

        async def descargar(numero, media_id):
            return FOTO, "image/jpeg"

        async def sin_llave(user_id, *, sb_get):
            return None
        with mock.patch.object(wm, "descargar_media", descargar), \
                mock.patch.object(iap, "llave_de", sin_llave), mock.patch.object(media, "httpx", h):
            tipo, texto, contenido, mime, sufijo = _run(wm.materializar_mensaje(
                {"type": "image", "image": {"id": "m1", "caption": ""}}, {"user_id": "u1"}))
        self.assertEqual((tipo, texto, contenido, sufijo), ("image", "[foto]", FOTO, "foto"))
        self.assertEqual(h.llamadas, [])

    def test_webhook_con_llave_usa_la_del_usuario(self):
        import routers.whatsapp_media_ai as media
        h = _Httpx([_chatgpt_texto("Un comprobante de pago.")])

        async def con_llave(user_id, *, sb_get):
            return dict(CHATGPT, user_id=user_id)
        with mock.patch.object(iap, "llave_de", con_llave), mock.patch.object(media, "httpx", h):
            self.assertEqual(_run(media.describir_imagen(FOTO, "image/jpeg", "u1")), "Un comprobante de pago.")
        self.assertEqual(h.llamadas[0][1]["Authorization"], "Bearer sk-suya")


# ── 2. Alta automática de colegas ───────────────────────────────────────────
class AltaDeColegas(unittest.TestCase):
    MENSAJES = [{"body": "[foto]", "_imagen": 1}, {"body": "Casa en venta en Chapultepec $3,000,000"}]

    def _extraer(self, h, llave, on_falla=None):
        from tests.test_whatsapp_alta_colegas import _png
        return _run(ac.extraer_con_vision(self.MENSAJES, {1: _png(1)}, [], httpx=h, llave=llave, log=_Log(),
                                          on_llave_falla=on_falla))

    def test_sin_llave_no_analiza_y_no_falla(self):
        h = _Httpx([])
        self.assertEqual(self._extraer(h, None), [])
        self.assertEqual(h.llamadas, [])

    def test_con_chatgpt_manda_las_imagenes_y_lee_el_json(self):
        h = _Httpx([_chatgpt_texto('{"propiedades":[{"tipo":"casa","fotos":[1]}]}')])
        self.assertEqual(self._extraer(h, CHATGPT), [{"tipo": "casa", "fotos": [1]}])
        url, headers, cuerpo = h.llamadas[0]
        self.assertIn("api.openai.com", url)
        self.assertEqual(headers["Authorization"], "Bearer sk-suya")
        tipos = [p["type"] for p in cuerpo["messages"][0]["content"]]
        self.assertIn("image_url", tipos)

    def test_llave_rota_avisa_y_cierra_la_tanda(self):
        avisos = []

        async def falla(cfg, status, err):
            avisos.append(status)
        h = _Httpx([_Resp(429, {"error": {"code": "insufficient_quota"}})])
        self.assertEqual(self._extraer(h, CHATGPT, falla), [])
        self.assertEqual(avisos, [429])

    def test_saturacion_pasajera_se_reintenta(self):
        h = _Httpx([_Resp(529, {"error": "overloaded"})])
        with self.assertRaises(RuntimeError):
            self._extraer(h, CLAUDE)

    def test_la_tanda_pide_la_vision_con_el_usuario_de_la_cuenta(self):
        from tests.test_whatsapp_alta_colegas import YO, _Mundo
        m = _Mundo()
        tanda = {"id": "t1", "user_id": YO, "wa_id": "5214431112233", "contacto_id": "c1",
                 "conversacion_id": "conv1", "numero_id": "num1", "mensaje_ids": []}
        _run(ac.evaluar_tanda(tanda, m.deps))
        self.assertEqual(m.vision_user_ids, [YO])

    def test_el_runtime_ya_no_usa_la_llave_del_servidor(self):
        fuente = (ROOT / "routers" / "whatsapp_alta_colegas_api.py").read_text(encoding="utf-8")
        self.assertNotIn("anthropic_api_key", fuente)
        self.assertIn("llave_de(user_id", fuente)


# ── 3. Modo asesor ──────────────────────────────────────────────────────────
TOOLS = [{"name": "buscar_contacto", "description": "Busca", "input_schema": {
    "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}]


class ModoAsesor(unittest.TestCase):
    def _correr(self, h, llave, on_falla=None):
        enviados, guardados, herramientas = [], [], []

        async def llave_de(uid):
            return llave

        async def entren(*a):
            return {"zona_horaria": None}

        async def sb_get(*a, **k):
            return []

        async def tool(uid, nombre, args, zona, conv):
            herramientas.append((nombre, args))
            return "Encontré a Lorena Flores (id=c9)."

        async def send(numero, wa_id, texto):
            enviados.append(texto)
            return "wamid.out"

        async def guardar(*a):
            guardados.append(a)

        item = {"conversacion_id": "conv1", "contacto_id": "c1", "wa_id": "5214430000000",
                "texto": "Agrega nota a Lorena: quiere ver el sábado"}
        _run(_broq_asesor_core(item, {"id": "num1"}, "u1", _entrenamiento_de=entren, sb_get=sb_get,
                               HISTORY_LIMIT=20, _fmt_fecha_larga=lambda d: "hoy", _hora_local=lambda z: None,
                               httpx=h, ASESOR_TOOLS=TOOLS, log=_Log(), _asesor_ejecutar_tool=tool,
                               _wa_send_text=send, _guardar_mensaje=guardar, llave_de=llave_de,
                               on_llave_falla=on_falla))
        return enviados, guardados, herramientas

    def test_sin_llave_no_responde_ni_gasta(self):
        h = _Httpx([])
        enviados, guardados, _ = self._correr(h, None)
        self.assertEqual((h.llamadas, enviados, guardados), ([], [], []))

    def test_con_claude_usa_herramientas_con_la_llave_del_usuario(self):
        h = _Httpx([
            _Resp(200, {"content": [{"type": "tool_use", "id": "t1", "name": "buscar_contacto",
                                     "input": {"query": "Lorena"}}], "stop_reason": "tool_use"}),
            _claude_texto("Listo, nota agregada a Lorena Flores."),
        ])
        enviados, _, herramientas = self._correr(h, CLAUDE)
        self.assertEqual(enviados, ["Listo, nota agregada a Lorena Flores."])
        self.assertEqual(herramientas, [("buscar_contacto", {"query": "Lorena"})])
        self.assertTrue(all(ll[1]["x-api-key"] == "sk-ant-suya" for ll in h.llamadas))

    def test_con_chatgpt_traduce_las_herramientas(self):
        h = _Httpx([
            _Resp(200, {"choices": [{"message": {"content": None, "tool_calls": [{
                "id": "c1", "type": "function",
                "function": {"name": "buscar_contacto", "arguments": json.dumps({"query": "Lorena"})}}]}}]}),
            _chatgpt_texto("Listo."),
        ])
        enviados, _, herramientas = self._correr(h, CHATGPT)
        self.assertEqual(enviados, ["Listo."])
        self.assertEqual(herramientas, [("buscar_contacto", {"query": "Lorena"})])
        url, headers, cuerpo = h.llamadas[0]
        self.assertIn("api.openai.com", url)
        self.assertEqual(cuerpo["tools"][0]["function"]["name"], "buscar_contacto")

    def test_llave_rota_avisa(self):
        avisos = []

        async def falla(cfg, status, err):
            avisos.append(status)
        h = _Httpx([_Resp(401, {"error": "invalid"})])
        enviados, _, _ = self._correr(h, CLAUDE, falla)
        self.assertEqual(avisos, [401])
        self.assertEqual(enviados, [NO_PUDE])
        self.assertEqual(len(h.llamadas), 1)


# ── 4. Recepción: sin respaldo con la llave del servidor ────────────────────
def _recepcion(h, **extra):
    from routers.whatsapp_brain import _recepcion2_responde_core
    from routers.whatsapp_training import (
        TRAINING_DEFAULTS, _calificacion_para_prompt, _conocimiento_para_prompt, _reglas_para_prompt,
    )

    async def nada(*a, **k):
        return None
    return _run(_recepcion2_responde_core(
        [{"role": "user", "content": "Busco casa"}], "ctx", {"nombre": "Chava"}, dict(TRAINING_DEFAULTS),
        TRAINING_DEFAULTS=TRAINING_DEFAULTS, _fmt_fecha_larga=lambda d: "hoy", _hora_local=lambda z: None,
        _calificacion_para_prompt=_calificacion_para_prompt, _reglas_para_prompt=_reglas_para_prompt,
        _conocimiento_para_prompt=_conocimiento_para_prompt, httpx=h,
        asyncio=type("A", (), {"sleep": staticmethod(nada)}), json=json,
        ANTHROPIC_BASE="https://api.anthropic.com/v1", ANTHROPIC_API_KEY="sk-broquer", WA2_MODEL="claude-x",
        log=_Log(), **extra))


def _ok_con_uso():
    return _Resp(200, {"content": [{"type": "text", "text": json.dumps(RESPUESTA)}],
                       "usage": {"input_tokens": 1200, "output_tokens": 80, "cache_read_input_tokens": 300}})


class Recepcion(unittest.TestCase):
    def test_si_su_llave_falla_no_contesta_el_servidor(self):
        avisos = []

        async def falla(cfg, status, err):
            avisos.append(status)
            return "Tu cuenta de ChatGPT se quedó sin saldo."
        h = _Httpx([_Resp(429, {"error": {"code": "insufficient_quota"}})])
        r = _cerebro(h, llave=CHATGPT, on_falla=falla)
        self.assertEqual(avisos, [429])
        self.assertTrue(r["_falla_tecnica"])
        self.assertEqual(r["_falla_llave_propia"], "Tu cuenta de ChatGPT se quedó sin saldo.")
        self.assertEqual(len(h.llamadas), 1)
        self.assertNotIn("sk-broquer", json.dumps(h.llamadas))

    def test_llave_ya_rota_no_llama_a_nadie(self):
        h = _Httpx([])
        r = _recepcion(h, llave=None, llave_rota="Tu cuenta de Claude se quedó sin saldo.")
        self.assertEqual(h.llamadas, [])
        self.assertTrue(r["_falla_tecnica"])
        self.assertEqual(r["_falla_llave_propia"], "Tu cuenta de Claude se quedó sin saldo.")

    def test_el_chat_pasa_a_manual_con_el_motivo(self):
        m = _MundoProspecto({"id": "c1", "nombre": "Lorena", "notas": []}, None,
                            {"reply": "Dame un momento, por favor.", "_falla_tecnica": True,
                             "_falla_llave_propia": "Tu cuenta de Claude se quedó sin saldo."})
        m.correr("¿Sigue disponible?")
        self.assertIn(("wa2_conversaciones", {"ai_enabled": False, "ia_modo": "off"}), m.patches)
        notas = [t for k, t in m.posts if k == "nota"]
        self.assertEqual(len(notas), 1)
        self.assertIn("Tu cuenta de Claude se quedó sin saldo.", notas[0])
        self.assertNotRegex(notas[0], r"Broquer|Cecil")
        self.assertIn("La IA no pudo contestar", m.pushes)

    def test_sin_llave_propia_usa_la_del_servidor_y_lo_registra(self):
        registrado = []
        h = _Httpx([_ok_con_uso()])
        r = _recepcion(h, registrar_uso=lambda ti, to: registrado.append((ti, to)))
        self.assertEqual(r["reply"], RESPUESTA["reply"])
        self.assertEqual(h.llamadas[0][1]["x-api-key"], "sk-broquer")
        self.assertEqual(registrado, [(1500, 80)])

    def test_con_llave_propia_no_se_registra_como_gasto_del_servidor(self):
        registrado = []
        h = _Httpx([_ok_con_uso()])
        r = _recepcion(h, llave=CLAUDE, registrar_uso=lambda ti, to: registrado.append((ti, to)))
        self.assertEqual(r["reply"], RESPUESTA["reply"])
        self.assertEqual(h.llamadas[0][1]["x-api-key"], "sk-ant-suya")
        self.assertEqual(registrado, [])


class EstadoDeLaLlave(unittest.TestCase):
    def _estado(self, filas):
        async def sb_get(tabla, params):
            return filas
        return _run(iap.estado_llave("u1", sb_get=sb_get))

    def test_ninguna_rota_y_propia(self):
        self.assertEqual(self._estado([]), ("ninguna", None, ""))
        estado, cfg, motivo = self._estado([{"proveedor": "openai", "valida": False,
                                             "error": "Tu cuenta de ChatGPT se quedó sin saldo."}])
        self.assertEqual((estado, cfg, motivo), ("rota", None, "Tu cuenta de ChatGPT se quedó sin saldo."))
        with mock.patch.object(iap, "descifrar_token", lambda v: "sk-suya-" + "x" * 30):
            estado, cfg, _ = self._estado([{"proveedor": "openai", "valida": True, "llave": "cifrada",
                                            "modelo": "gpt-5-mini"}])
        self.assertEqual((estado, cfg["llave"], cfg["modelo"]), ("propia", "sk-suya-" + "x" * 30, "gpt-5-mini"))

    def test_aviso_de_falla_sin_marca_y_dice_que_pasa_a_manual(self):
        pushes = []

        async def patch(*a):
            return [{}]

        async def push(uid, titulo, cuerpo, datos=None):
            pushes.append(cuerpo)
        motivo = _run(iap.marcar_falla(CHATGPT, 401, "invalid", sb_patch=patch, enviar_push=push, log=_Log()))
        self.assertIn("ya no es válida", motivo)
        self.assertIn("pasan a manual", pushes[0])
        self.assertNotRegex(pushes[0], r"Broquer|Cecil")

    def test_sumar_uso_de_ambos_proveedores(self):
        uso = {}
        iap.sumar_uso(uso, "anthropic", {"usage": {"input_tokens": 10, "output_tokens": 2,
                                                   "cache_creation_input_tokens": 5}})
        iap.sumar_uso(uso, "openai", {"usage": {"prompt_tokens": 7, "completion_tokens": 3}})
        self.assertEqual(uso, {"tokens_in": 22, "tokens_out": 5})


class NuncaLaLlaveDelServidor(unittest.TestCase):
    """Ninguna pieza de la IA de WhatsApp, salvo Recepción sin llave propia,
    vuelve a tocar settings.anthropic_api_key."""

    def test_fotos_alta_y_asesor(self):
        for ruta in ("routers/whatsapp_media_ai.py", "routers/whatsapp_alta_colegas_api.py",
                     "routers/whatsapp_alta_colegas.py", "routers/whatsapp_advisor_brain.py"):
            fuente = (ROOT / ruta).read_text(encoding="utf-8")
            self.assertNotRegex(fuente, r"(?i)anthropic_api_key", ruta)
        runtime = (ROOT / "routers" / "whatsapp_cloud_runtime.py").read_text(encoding="utf-8")
        inicio = runtime.index("async def _describir_imagen_core")
        cuerpo = runtime[inicio:runtime.index("\nasync def ", inicio + 10)]
        self.assertNotIn("ANTHROPIC_API_KEY", cuerpo)
        raiz = (ROOT / "whatsapp.py").read_text(encoding="utf-8")
        for funcion in ("_describir_imagen", "_broq_asesor"):
            i = raiz.index(f"async def {funcion}(")
            self.assertNotIn("ANTHROPIC_API_KEY", raiz[i:raiz.index("\n\n\n", i)], funcion)


# ── usage_logs: lo que sí se gasta con llaves del servidor ──────────────────
class RegistroDeUso(unittest.TestCase):
    def test_notas_de_voz_registran_los_segundos(self):
        registrado, enviado = [], {}

        class _Cliente:
            def __init__(self, timeout=None): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

            async def post(self, url, headers=None, data=None, files=None):
                enviado.update(data)
                return _Resp(200, {"text": "Quiero ver la casa", "duration": 12.5})

        h = type("H", (), {"AsyncClient": _Cliente})
        texto = _run(_transcribir_audio_core(b"ogg", "audio/ogg", GROQ_API_KEY="gsk", httpx=h,
                                             GROQ_BASE="https://api.groq.com/openai/v1", log=_Log(),
                                             user_id="u1", registrar_audio=lambda u, s: registrado.append((u, s))))
        self.assertEqual(texto, "Quiero ver la casa")
        self.assertEqual(enviado["response_format"], "verbose_json")   # trae la duración
        self.assertEqual(registrado, [("u1", 12.5)])

    def test_la_bandeja_pasa_el_usuario_a_transcripcion_y_fotos(self):
        ingest = (ROOT / "routers" / "whatsapp_webhook_ingest.py").read_text(encoding="utf-8")
        self.assertIn('_transcribir_audio(media_bytes, media_mime, numero.get("user_id") or "")', ingest)
        self.assertIn('_describir_imagen(media_bytes, media_mime, numero.get("user_id") or "")', ingest)

    def test_chat_claude_registra_con_el_usuario_y_la_respuesta(self):
        import routers.chat_claude as cc
        registrado = []

        class _Cliente:
            def __init__(self, timeout=None): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

            async def post(self, url, headers=None, json=None):
                return _Resp(200, {"content": [{"type": "text", "text": "Hola"}],
                                   "usage": {"input_tokens": 5, "output_tokens": 1}})

        async def uid(request):
            return "u1"

        async def pais(uid):
            return "MX"
        app = FastAPI()
        app.include_router(cc.create_router(lambda: {
            "get_user_id_from_token": uid, "exigir_cupo": lambda *a: None, "exigir_sesion": lambda *a: None,
            "ANTHROPIC_API_KEY": "sk-servidor", "ANTHROPIC_BASE": "https://api.anthropic.com/v1",
            "_request_modulo": lambda request, fallback: fallback,
            "_track_anthropic": lambda *a: registrado.append(a), "SHAARK_SYSTEM_PROMPT": "s"}))
        with mock.patch.object(cc.httpx, "AsyncClient", _Cliente), mock.patch.object(cc, "pais_de_usuario", pais):
            r = TestClient(app).post("/chat-claude", json={"messages": [{"role": "user", "content": "Hola"}]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["choices"][0]["message"]["content"], "Hola")
        self.assertEqual(len(registrado), 1)
        uid_, modulo, herramienta, data, modelo = registrado[0]
        self.assertEqual((uid_, modulo, herramienta), ("u1", "home", "/chat-claude"))
        self.assertEqual(data["usage"]["input_tokens"], 5)

    def test_demo_sin_cuenta_tambien_se_registra(self):
        import core.telemetry as tel
        filas = []

        async def post_rows(tabla, fila, **k):
            filas.append((tabla, fila))

        async def correr():
            tel._track_anthropic_sin_usuario("demo", "/demo-live/chat",
                                             {"usage": {"input_tokens": 1000, "output_tokens": 100}})
            await asyncio.sleep(0)
            await asyncio.sleep(0)
        ajustes = mock.Mock(supabase_url="https://x", supabase_service_key="k")
        with mock.patch.object(tel, "post_rows", post_rows), mock.patch.object(tel, "settings", ajustes):
            _run(correr())
        self.assertEqual(len(filas), 1)
        tabla, fila = filas[0]
        self.assertEqual((tabla, fila["user_id"], fila["modulo"], fila["tokens_in"]), ("usage_logs", None, "demo", 1000))
        self.assertGreater(fila["costo_usd"], 0)

    def test_cada_llamada_con_llave_del_servidor_se_registra(self):
        casos = {
            "routers/agente.py": ['_track_anthropic(user_id, _request_modulo(request, "home"), "/agent", data',
                                  'herramienta="/transcribir"'],
            "routers/finanzas.py": ['_track_anthropic(uid, "finanzas", "/finanzas/ticket", data'],
            "routers/demo_live.py": ['_track_anthropic_sin_usuario("demo", "/demo-live/chat"',
                                     '_track_anthropic_sin_usuario("demo", "/demo-live/whatsapp/enviar"'],
            "whatsapp.py": ['_registrador_servidor(user_id, "recepcion")', 'herramienta="nota-voz-transcripcion"'],
        }
        for ruta, esperados in casos.items():
            fuente = (ROOT / ruta).read_text(encoding="utf-8")
            for esperado in esperados:
                self.assertIn(esperado, fuente, ruta)
        # Cada POST a Anthropic del agente se registra (una vez por vuelta).
        agente = (ROOT / "routers" / "agente.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"/messages\"", agente)), 1)


if __name__ == "__main__":
    unittest.main()

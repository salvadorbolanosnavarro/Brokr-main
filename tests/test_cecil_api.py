"""API, MCP y OAuth de Cecil (paquete cecil_api/)."""
import asyncio
import base64
import dataclasses
import hashlib
import json
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from core.config import settings
from cecil_api import acceso, catalogo, ejecucion, llaves, montaje, oauth, sesion
from cecil_api.como_usuario import ComoUsuario
from cecil_api.errores import ErrorCecil

LLAVE = "cecil_sk_" + "a" * 43
USUARIO = "11111111-1111-1111-1111-111111111111"
CONFIG = dataclasses.replace(settings, cecil_api_activa=True, cecil_ui_user_ids=USUARIO,
                             cecil_api_secreto="secreto-de-prueba", supabase_url="https://sb.test",
                             supabase_anon_key="anon", supabase_service_key="service")


def app_cecil() -> FastAPI:
    app = FastAPI()
    montaje.montar(app)
    return app


class Base(unittest.TestCase):
    permisos = ["leer:*", "escribir:*"]

    def setUp(self):
        self.parches = [
            patch.object(acceso, "settings", CONFIG),
            patch.object(oauth, "settings", CONFIG),
            patch.object(llaves, "verificar", AsyncMock(side_effect=self._verificar)),
            patch.object(acceso, "puede_usar_api", AsyncMock(return_value=True)),
            patch.object(ejecucion, "_anotar", lambda *a, **k: None),
        ]
        for p in self.parches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.parches])
        self.cliente = TestClient(app_cecil())

    def _verificar(self, texto):
        if texto == LLAVE:
            return {"id": "llave-1", "user_id": USUARIO, "permisos": list(self.permisos)}
        return None

    def h(self):
        return {"Authorization": f"Bearer {LLAVE}"}


class CatalogoTests(unittest.TestCase):
    def test_operaciones_unicas_y_bien_declaradas(self):
        ops = catalogo.operaciones()
        self.assertGreaterEqual(len(ops), 40)
        rutas = {(o.metodo, o.ruta) for o in ops}
        self.assertEqual(len(rutas), len(ops), "dos operaciones con la misma ruta")
        for o in ops:
            self.assertIn(o.modulo, catalogo.MODULOS)
            self.assertTrue(o.descripcion and o.titulo)
            for r in o.requeridos:
                self.assertIn(r, o.propiedades, o.nombre)
            if o.accion == "leer":
                self.assertFalse(o.destructiva, o.nombre)

    def test_cubre_los_modulos_pedidos(self):
        modulos = {o.modulo for o in catalogo.operaciones()}
        for m in ("propiedades", "contactos", "tareas", "whatsapp", "finanzas", "estadisticas", "campanas", "isr", "acm"):
            self.assertIn(m, modulos)

    def test_validar_convierte_y_rechaza(self):
        op = catalogo.obtener("propiedades_buscar")
        a = catalogo.validar(op, {"precio_min": "1,500,000", "recamaras_min": "3", "archivadas": "si"})
        self.assertEqual(a["precio_min"], 1500000.0)
        self.assertEqual(a["recamaras_min"], 3)
        self.assertTrue(a["archivadas"])
        self.assertEqual(a["limite"], 50)
        with self.assertRaises(ErrorCecil):
            catalogo.validar(op, {"orden": "raro"})
        with self.assertRaises(ErrorCecil):
            catalogo.validar(op, {"campo_inventado": 1})
        with self.assertRaises(ErrorCecil):
            catalogo.validar(op, {"limite": 1000})
        with self.assertRaises(ErrorCecil):
            catalogo.validar(catalogo.obtener("tarea_crear"), {})


class LlavesTests(unittest.TestCase):
    def test_formato_y_permisos(self):
        nueva = llaves.generar()
        self.assertTrue(llaves.parece_llave(nueva))
        self.assertFalse(llaves.parece_llave("eyJhbGciOi.x.y"))
        self.assertEqual(llaves.normalizar_permisos(None, catalogo.MODULOS), ["leer:*"])
        self.assertEqual(llaves.normalizar_permisos(["escribir:tareas", "leer:*"], catalogo.MODULOS), ["escribir:tareas", "leer:*"])
        with self.assertRaises(ErrorCecil):
            llaves.normalizar_permisos(["borrar:*"], catalogo.MODULOS)
        with self.assertRaises(ErrorCecil):
            llaves.normalizar_permisos(["leer:bancos"], catalogo.MODULOS)
        self.assertTrue(llaves.permite(["leer:*"], "leer", "finanzas"))
        self.assertFalse(llaves.permite(["leer:*"], "escribir", "finanzas"))
        self.assertTrue(llaves.permite(["escribir:tareas"], "escribir", "tareas"))
        self.assertFalse(llaves.permite(["escribir:tareas"], "escribir", "contactos"))

    def test_verificar_respeta_revocadas_y_vencidas(self):
        llaves._cache.clear()
        filas = [{"id": "1", "user_id": USUARIO, "permisos": ["leer:*"], "revocada_en": None,
                  "expira_en": "2020-01-01T00:00:00+00:00", "ultimo_uso_en": None}]
        with patch.object(llaves, "get_rows", AsyncMock(return_value=filas)), \
                patch.object(llaves, "patch_rows_no_response", AsyncMock()):
            self.assertIsNone(asyncio.run(llaves.verificar(LLAVE)))
            llaves._cache.clear()
            filas[0]["expira_en"] = None
            self.assertEqual(asyncio.run(llaves.verificar(LLAVE))["user_id"], USUARIO)
            llaves._cache.clear()
            filas[0]["revocada_en"] = "2026-01-01T00:00:00+00:00"
            self.assertIsNone(asyncio.run(llaves.verificar(LLAVE)))
        llaves._cache.clear()


class AccesoTests(unittest.TestCase):
    def setUp(self):
        acceso.olvidar()

    def correr(self, user, respuestas, activa=True):
        cfg = dataclasses.replace(CONFIG, cecil_api_activa=activa)
        with patch.object(acceso, "settings", cfg), patch.object(acceso, "get_rows", AsyncMock(side_effect=respuestas)):
            return asyncio.run(acceso.puede_usar_api(user))

    def test_apagada_cierra_todo(self):
        self.assertFalse(self.correr(USUARIO, [], activa=False))

    def test_dueno_y_equipo(self):
        self.assertTrue(self.correr(USUARIO, [[{"activo": True}]]))
        acceso.olvidar()
        miembro = "22222222-2222-2222-2222-222222222222"
        self.assertTrue(self.correr(miembro, [[{"activo": True}], [{"org_id": "org"}], [{"id": "org"}]]))
        acceso.olvidar()
        self.assertFalse(self.correr(miembro, [[{"activo": True}], [{"org_id": "otra"}], []]))
        acceso.olvidar()
        self.assertFalse(self.correr(USUARIO, [[{"activo": False}]]), "cuenta desactivada")

    def test_empresa_abierta_solo_para_la_api(self):
        agente = "33333333-3333-3333-3333-333333333333"
        cfg = dataclasses.replace(CONFIG, cecil_api_org_ids="org-navarro")

        def correr(respuestas):
            acceso.olvidar()
            with patch.object(acceso, "settings", cfg), patch.object(acceso, "get_rows", AsyncMock(side_effect=respuestas)):
                return asyncio.run(acceso.puede_usar_api(agente))

        self.assertTrue(correr([[{"activo": True}], [{"org_id": "org-navarro"}]]))
        self.assertFalse(correr([[{"activo": True}], [], []]), "sin membresía activa")
        self.assertFalse(correr([[{"activo": False}]]), "cuenta desactivada")
        self.assertFalse(correr([[{"activo": True}], [{"org_id": "otra"}], []]))


class SesionTests(unittest.TestCase):
    def setUp(self):
        sesion.olvidar()

    def correr(self, manejador):
        transporte = httpx.MockTransport(manejador)
        real = httpx.AsyncClient
        with patch.object(sesion, "settings", CONFIG), patch("core.database.settings", CONFIG), \
                patch.object(sesion.httpx, "AsyncClient", lambda **kw: real(transport=transporte, **kw)):
            return asyncio.run(sesion.token_de(USUARIO))

    def test_enlace_magico_sin_correo_y_verificacion(self):
        vistos = []

        def manejador(req: httpx.Request):
            vistos.append(req.url.path)
            if req.url.path.endswith(f"/admin/users/{USUARIO}"):
                self.assertEqual(req.headers["authorization"], "Bearer service")
                return httpx.Response(200, json={"email": "a@b.co"})
            if req.url.path.endswith("/admin/generate_link"):
                self.assertEqual(json.loads(req.content)["type"], "magiclink")
                return httpx.Response(200, json={"hashed_token": "h"})
            if req.url.path.endswith("/verify"):
                self.assertEqual(json.loads(req.content)["token_hash"], "h")
                return httpx.Response(200, json={"access_token": "tok", "refresh_token": "r", "expires_in": 3600,
                                                 "user": {"id": USUARIO}})
            return httpx.Response(404)

        self.assertEqual(self.correr(manejador), "tok")
        self.assertTrue(any(p.endswith("/admin/generate_link") for p in vistos))
        # Segunda vez sale de memoria, sin red.
        self.assertEqual(self.correr(lambda r: httpx.Response(500)), "tok")

    def test_rechaza_sesion_de_otra_cuenta(self):
        def manejador(req):
            if req.url.path.endswith(f"/admin/users/{USUARIO}"):
                return httpx.Response(200, json={"email": "a@b.co"})
            if req.url.path.endswith("/admin/generate_link"):
                return httpx.Response(200, json={"properties": {"hashed_token": "h"}})
            return httpx.Response(200, json={"access_token": "x", "user": {"id": "otra"}})
        with self.assertRaises(ErrorCecil):
            self.correr(manejador)


class InternoTests(unittest.TestCase):
    def test_llamada_interna_con_sesion_y_marca_cecil(self):
        app = FastAPI()

        @app.get("/eco")
        async def eco(request: Request):
            return {"auth": request.headers.get("authorization"), "origin": request.headers.get("origin"), "q": request.query_params.get("q")}

        @app.get("/falla")
        async def falla():
            from fastapi import HTTPException
            raise HTTPException(403, "No tienes permiso.")

        with patch.object(sesion, "token_de", AsyncMock(return_value="tok-usuario")):
            c = ComoUsuario(app, USUARIO)
            r = asyncio.run(c.interno("GET", "/eco", params={"q": "x", "vacio": None}))
            self.assertEqual(r, {"auth": "Bearer tok-usuario", "origin": "https://cecilapp.co", "q": "x"})
            with self.assertRaises(ErrorCecil) as e:
                asyncio.run(c.interno("GET", "/falla"))
            self.assertEqual((e.exception.status, e.exception.mensaje), (403, "No tienes permiso."))

    def test_401_de_un_servicio_conectado_no_invalida_la_llave(self):
        app = FastAPI()

        @app.get("/facebook")
        async def facebook():
            from fastapi import HTTPException
            raise HTTPException(401, "Error validating access token.")

        token = AsyncMock(return_value="tok-usuario")
        with patch.object(sesion, "token_de", token):
            with self.assertRaises(ErrorCecil) as e:
                asyncio.run(ComoUsuario(app, USUARIO).interno("GET", "/facebook"))
        self.assertEqual(e.exception.status, 409)
        self.assertIn("Vuelve a conectarlo", e.exception.mensaje)
        self.assertEqual(token.await_count, 2)  # primero renueva la sesión de Cecil


class LeerTodoTests(unittest.TestCase):
    def test_cuenta_y_trae_todas_las_paginas_en_orden_estable(self):
        from cecil_api.util import leer_todo

        class Cliente:
            pedidos: list = []

            async def contar(self, tabla, params):
                self.filtro = params
                return 2500

            async def leer(self, tabla, params):
                self.pedidos.append(params)
                inicio, n = int(params["offset"]), int(params["limit"])
                return [{"id": i} for i in range(inicio, inicio + n)]

        c = Cliente()
        filas = asyncio.run(leer_todo(c, "contactos", {"select": "id,estatus", "user_id": "eq.x"}, maximo=200_000))
        self.assertEqual([f["id"] for f in filas], list(range(2500)))
        self.assertEqual(c.filtro, {"user_id": "eq.x"})
        self.assertEqual(sorted(p["offset"] for p in c.pedidos), ["0", "1000", "2000"])
        self.assertTrue(all(p["order"] == "id.asc" for p in c.pedidos))


class RestTests(Base):
    def test_sin_llave_y_llave_mala(self):
        self.assertEqual(self.cliente.get("/cecil/v1/propiedades").status_code, 401)
        r = self.cliente.get("/cecil/v1/propiedades", headers={"Authorization": "Bearer cecil_sk_" + "b" * 43})
        self.assertEqual(r.status_code, 401)

    def test_busqueda_de_inmuebles_con_filtros_y_rls(self):
        leer = AsyncMock(return_value=[{"id": "p1", "titulo": "Casa", "fotos": ["a.jpg", "b.jpg"]}])
        with patch.object(ComoUsuario, "leer", leer):
            r = self.cliente.get("/cecil/v1/propiedades?q=Chapultepec&operacion=venta&precio_max=5000000&limite=10", headers=self.h())
        self.assertEqual(r.status_code, 200, r.text)
        datos = r.json()
        self.assertEqual(datos["propiedades"][0]["foto_principal"], "a.jpg")
        self.assertNotIn("fotos", datos["propiedades"][0])
        tabla, params = leer.call_args.args
        self.assertEqual(tabla, "propiedades")
        self.assertIn("titulo.ilike.*Chapultepec*", params["or"])
        self.assertEqual(params["and"], "(precio.lte.5000000.0)")
        self.assertEqual(params["archivada"], "not.is.true")
        self.assertNotIn("user_id", params, "el alcance lo decide RLS, no un filtro por dueño")

    def test_llave_de_solo_lectura_no_escribe(self):
        self.permisos = ["leer:*"]
        r = self.cliente.post("/cecil/v1/contactos", headers=self.h(), json={"nombre": "Ana"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("escribir:contactos", r.json()["error"])

    def test_permiso_por_modulo(self):
        self.permisos = ["leer:tareas"]
        self.assertEqual(self.cliente.get("/cecil/v1/finanzas/resumen", headers=self.h()).status_code, 403)

    def test_editar_contacto_usa_el_endpoint_con_reglas_de_empresa(self):
        interno = AsyncMock(return_value={"ok": True})
        with patch.object(ComoUsuario, "interno", interno), \
                patch.object(ComoUsuario, "leer", AsyncMock(return_value=[{"id": "c1", "nombre": "Ana"}])):
            r = self.cliente.patch("/cecil/v1/contactos/c1", headers=self.h(), json={"estatus": "cita", "user_id": "x"})
        self.assertEqual(r.status_code, 400, "campos desconocidos se rechazan")
        with patch.object(ComoUsuario, "interno", interno), \
                patch.object(ComoUsuario, "leer", AsyncMock(return_value=[{"id": "c1", "nombre": "Ana"}])):
            r = self.cliente.patch("/cecil/v1/contactos/c1", headers=self.h(), json={"estatus": "cita"})
        self.assertEqual(r.status_code, 200, r.text)
        interno.assert_awaited_with("PATCH", "/org/contactos/c1", json={"estatus": "cita"})

    def test_crear_tarea_en_hora_de_mexico_con_vinculos(self):
        rest = AsyncMock(side_effect=[[{"id": "t1", "titulo": "Visita"}], None])
        with patch.object(ComoUsuario, "rest", rest), patch.object(ComoUsuario, "org_id", AsyncMock(return_value="org1")):
            r = self.cliente.post("/cecil/v1/tareas", headers=self.h(), json={
                "titulo": "Visita", "fecha": "2026-12-05", "hora": "17:30", "contacto_id": "c1"})
        self.assertEqual(r.status_code, 200, r.text)
        fila = rest.await_args_list[0].kwargs["json"]
        self.assertEqual(fila["fecha_entrega"], "2026-12-05T23:30:00+00:00")
        self.assertEqual((fila["user_id"], fila["org_id"]), (USUARIO, "org1"))
        self.assertEqual(rest.await_args_list[1].args[1], "tareas_contactos")

    def test_finanzas_pasa_por_el_endpoint_de_la_app(self):
        interno = AsyncMock(return_value={"ingresos": 10})
        with patch.object(ComoUsuario, "interno", interno):
            r = self.cliente.get("/cecil/v1/finanzas/resumen?desde=2026-11-01&hasta=2026-11-30", headers=self.h())
        self.assertEqual(r.json(), {"ingresos": 10})
        interno.assert_awaited_with("GET", "/finanzas/resumen", params={"desde": "2026-11-01", "hasta": "2026-11-30"})

    def test_openapi_y_llaves_requieren_sesion_no_llave(self):
        doc = self.cliente.get("/cecil/v1/openapi.json").json()
        self.assertIn("/v1/propiedades/{id}", doc["paths"])
        r = self.cliente.get("/cecil/v1/llaves", headers=self.h())
        self.assertEqual(r.status_code, 403)

    def test_icono_de_cecil_publico(self):
        for archivo, tipo in (("favicon.ico", "image/x-icon"), ("icon.png", "image/png"), ("icon.svg", "image/svg+xml")):
            r = self.cliente.get(f"/cecil/{archivo}")
            self.assertEqual((r.status_code, r.headers["content-type"]), (200, tipo))
            self.assertGreater(len(r.content), 100)
        self.assertEqual(self.cliente.get("/cecil/llaves").status_code, 200)
        portada = self.cliente.get("/cecil/v1", headers={"Accept": "text/html"})
        self.assertIn('href="/icon.png"', portada.text)
        self.assertEqual(self.cliente.get("/cecil/v1").json()["nombre"], "API de Cecil")

    def test_rutas_de_broquer_no_cambian(self):
        self.assertFalse(any(p.startswith("/cecil") for p in self.cliente.app.openapi().get("paths", {})))


class McpTests(Base):
    def rpc(self, metodo, params=None, id_=1, headers=None):
        return self.cliente.post("/cecil/mcp", headers=headers if headers is not None else self.h(),
                                 json={"jsonrpc": "2.0", "id": id_, "method": metodo, "params": params or {}})

    def test_sin_llave_pide_oauth(self):
        r = self.rpc("initialize", headers={})
        self.assertEqual(r.status_code, 401)
        self.assertIn("resource_metadata=", r.headers["www-authenticate"])

    def test_initialize_y_lista_filtrada(self):
        r = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}})
        self.assertEqual(r.json()["result"]["protocolVersion"], "2025-06-18")
        nombres = {t["name"] for t in self.rpc("tools/list").json()["result"]["tools"]}
        self.assertIn("contacto_crear", nombres)
        self.permisos = ["leer:*"]
        herramientas = self.rpc("tools/list").json()["result"]["tools"]
        self.assertNotIn("contacto_crear", {t["name"] for t in herramientas})
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in herramientas))

    def test_notificacion_sin_respuesta(self):
        r = self.cliente.post("/cecil/mcp", headers=self.h(), json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(r.status_code, 202)

    def test_llamada_y_error_de_herramienta(self):
        with patch.object(ComoUsuario, "interno", AsyncMock(return_value={"miembros": []})):
            r = self.rpc("tools/call", {"name": "equipo_listar", "arguments": {}}).json()["result"]
        self.assertFalse(r["isError"])
        self.assertEqual(r["structuredContent"], {"miembros": []})
        with patch.object(ComoUsuario, "leer", AsyncMock(return_value=[])):
            r = self.rpc("tools/call", {"name": "propiedad_ver", "arguments": {"id": "no-es-uuid"}}).json()["result"]
        self.assertTrue(r["isError"])
        self.assertIn("404", r["content"][0]["text"])
        self.permisos = ["leer:*"]
        r = self.rpc("tools/call", {"name": "contacto_crear", "arguments": {"nombre": "x"}}).json()
        self.assertEqual(r["error"]["code"], -32602)


class OAuthTests(Base):
    def test_flujo_completo_con_pkce(self):
        reg = self.cliente.post("/cecil/oauth/register", json={"client_name": "Claude", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]})
        self.assertEqual(reg.status_code, 201)
        client_id = reg.json()["client_id"]
        verificador = "v" * 50
        reto = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).decode().rstrip("=")
        p = {"response_type": "code", "client_id": client_id, "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
             "state": "xyz", "code_challenge": reto, "code_challenge_method": "S256"}
        pagina = self.cliente.get("/cecil/oauth/authorize", params=p)
        self.assertEqual(pagina.status_code, 200)
        self.assertIn("<strong>claude.ai</strong>", pagina.text, "muestra a qué sitio regresa")
        malo = dict(p, redirect_uri="https://malo.example/cb")
        self.assertEqual(self.cliente.get("/cecil/oauth/authorize", params=malo).status_code, 400)
        crear = AsyncMock(return_value={"llave": LLAVE})
        with patch.object(oauth, "_usuario_por_contrasena", AsyncMock(return_value=USUARIO)), patch.object(llaves, "crear", crear):
            r = self.cliente.post("/cecil/oauth/authorize", data={**p, "email": "a@b.co", "password": "x"}, follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(crear.await_args.args[2], ["leer:*"], "sin la casilla de escribir, solo lectura")
        q = parse_qs(urlsplit(r.headers["location"]).query)
        self.assertEqual(q["state"], ["xyz"])
        codigo = q["code"][0]
        cuerpo = {"grant_type": "authorization_code", "code": codigo, "client_id": client_id,
                  "redirect_uri": p["redirect_uri"], "code_verifier": "otro" * 12}
        self.assertEqual(self.cliente.post("/cecil/oauth/token", data=cuerpo).json()["error"], "invalid_grant")
        cuerpo["code_verifier"] = verificador
        tok = self.cliente.post("/cecil/oauth/token", data=cuerpo).json()
        self.assertEqual(tok["access_token"], LLAVE)
        self.assertEqual(self.cliente.post("/cecil/oauth/token", data=cuerpo).json()["error"], "invalid_grant", "un solo uso")

    def test_contrasena_mala_no_crea_llave(self):
        crear = AsyncMock()
        p = {"response_type": "code", "client_id": "zapier", "redirect_uri": "https://zapier.com/dashboard/auth/oauth/return/App1CLIAPI/"}
        with patch.object(oauth, "_usuario_por_contrasena", AsyncMock(return_value=None)), patch.object(llaves, "crear", crear):
            r = self.cliente.post("/cecil/oauth/authorize", data={**p, "email": "a@b.co", "password": "mala", "escribir": "1"})
        self.assertEqual(r.status_code, 400)
        crear.assert_not_awaited()

    def test_metadatos(self):
        m = self.cliente.get("/cecil/.well-known/oauth-authorization-server").json()
        self.assertEqual(m["token_endpoint"], "https://api.cecilapp.co/oauth/token")
        self.assertEqual(m["code_challenge_methods_supported"], ["S256"])


class ZapierTests(unittest.TestCase):
    def test_catalogo_de_zapier_al_dia(self):
        from cecil_api import zapier_export
        self.assertEqual(zapier_export.DESTINO.read_text(encoding="utf-8"), zapier_export.texto(),
                         "corre: python -m cecil_api.zapier_export")

    def test_cada_entrada_de_zapier_apunta_a_una_operacion_real(self):
        from cecil_api import zapier_export
        datos = zapier_export.exportar()
        for tipo in ("triggers", "acciones", "busquedas"):
            for e in datos[tipo]:
                op = catalogo.obtener(e["operacion"])
                self.assertIsNotNone(op)
                if tipo != "acciones":
                    self.assertEqual(op.accion, "leer", e["clave"])


if __name__ == "__main__":
    unittest.main()

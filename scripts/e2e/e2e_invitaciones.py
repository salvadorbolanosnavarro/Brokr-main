"""Invitaciones a empresas y ventana única, con las pantallas reales.

    python scripts/e2e/e2e_invitaciones.py                              # Broquer
    E2E_CECIL=dist/pages-pilot python scripts/e2e/e2e_invitaciones.py   # Cecil
Capturas opcionales en E2E_CAPTURAS=<carpeta>.
"""
import base64
import json
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from playwright.sync_api import sync_playwright  # noqa: E402

import harness as h  # noqa: E402
from tests.test_organizaciones_invitaciones import EMPRESA, EXISTE, Mundo, en  # noqa: E402

CAPTURAS = os.environ.get("E2E_CAPTURAS")
CLAVE = "ClavePrueba123"
VENTANA = ("Detectamos que algunos contactos e inmuebles no coinciden con los de tu equipo. ¿Quieres conservarlos? Si no, podemos "
           "actualizar tu cuenta para que veas exactamente lo mismo que tus compañeros. Si eliges conservarlos, le notificaremos al "
           "dueño de la empresa.")
AVISO = "Rodrigo decidió conservar los contactos e inmuebles de su cuenta anterior."
VISTAS = {}
hechos = 0


def bien(cond, texto):
    global hechos
    if not cond:
        raise AssertionError(texto)
    hechos += 1
    print("  ok", texto)


class Escena:
    """Un navegador limpio contra un Mundo nuevo."""

    def __init__(self, nav, base, ancho=390, alto=844):
        self.base, self.m = base, Mundo()
        self.sin_confirmar, self.auth, self.lecturas = set(), [], []
        self.cm = self.m.activo()
        self.api = self.cm.__enter__()
        self.ctx = nav.new_context(viewport={"width": ancho, "height": alto}, device_scale_factor=2,
                                   service_workers="block")  # si no, sus peticiones salen al servidor real
        self.p = self.ctx.new_page()
        self.errores = []
        self.p.on("pageerror", lambda e: self.errores.append(str(e)))
        h.instalar_mocks(self.p, h.FakeDB({"usuarios": []}))
        self.p.route("**/*", self.ruta)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.ctx.close()
        self.cm.__exit__(None, None, None)

    def sesion(self, uid):
        u = next(u for u in self.m.t["usuarios"] if u["id"] == uid)
        return {"access_token": self.jwt(uid, u["email"]), "refresh_token": "r", "user": {"id": uid, "email": u["email"]}}

    @staticmethod
    def jwt(uid, correo):
        b, _, f = h.fake_jwt(uid).split(".")
        cuerpo = base64.urlsafe_b64encode(json.dumps({"sub": uid, "email": correo, "exp": 4102444800}).encode()).decode().rstrip("=")
        return f"{b}.{cuerpo}.{f}"

    @staticmethod
    def quien(req):
        t = req.headers.get("authorization", "").replace("Bearer ", "").split(".")
        return json.loads(base64.urlsafe_b64decode(t[1] + "=="))["sub"] if len(t) == 3 else None

    def ruta(self, route):
        req = route.request
        url = urllib.parse.urlparse(req.url)

        def di(estado, data):
            route.fulfill(status=estado, headers={"content-type": "application/json", "access-control-allow-origin": "*"}, body=json.dumps(data))
        if req.method == "OPTIONS" or url.netloc.startswith("127."):
            return route.fallback()
        if url.netloc == "api.broquer.app" and (url.path.startswith("/org") or url.path.startswith("/auth/")):
            uid = self.quien(req)
            r = self.api.request(req.method, url.path + ("?" + url.query if url.query else ""), content=req.post_data or None,
                                 headers={"Authorization": "Bearer " + uid, "Content-Type": "application/json"} if uid else {})
            return di(r.status_code, r.json())
        if "supabase.co" not in url.netloc:
            return route.fallback()
        if url.path == "/rest/v1/usuarios" and req.method == "GET":
            return di(200, [{"id": self.quien(req), "nombre": "Persona Prueba", "telefono": "+524431234567", "rol": "agente", "pais": "MX"}])
        if url.path.startswith("/rest/v1/") and req.method == "GET":
            self.lecturas.append(url.path)
        if not url.path.startswith("/auth/v1/"):
            return route.fallback()
        paso, body = url.path[9:], json.loads(req.post_data or "{}")
        self.auth.append((paso, body, dict(urllib.parse.parse_qsl(url.query))))
        if paso == "user":
            uid = self.quien(req)
            return di(200, {"id": uid, "email": next(u["email"] for u in self.m.t["usuarios"] if u["id"] == uid)})
        if paso == "signup":
            uid = "nueva-" + str(len(self.m.t["usuarios"]))
            self.m.registrar(uid, body["email"], (body.get("data") or {}).get("inv"))
            self.sin_confirmar.add(uid)
            return di(200, {"id": uid, "email": body["email"], "identities": [{}]})
        if paso == "token":
            u = next((u for u in self.m.t["usuarios"] if u["email"] == body.get("email")), None)
            if not u or body.get("password") != CLAVE:
                return di(400, {"error_code": "invalid_credentials", "msg": "Invalid login credentials"})
            if u["id"] in self.sin_confirmar:
                return di(400, {"error_code": "email_not_confirmed", "msg": "Email not confirmed"})
            return di(200, self.sesion(u["id"]))
        return di(200, {})

    def invitar(self, correo):
        r = self.api.post("/org/invitar", json={"email": correo}, headers={"Authorization": "Bearer dueno"})
        assert r.status_code == 200, r.text
        return r.json()["link"].split("inv=")[1]

    def entrar_como(self, uid):
        s = self.sesion(uid)
        self.p.goto(self.base + "/aviso-privacidad.html")
        self.p.evaluate("""s => { localStorage.clear(); sessionStorage.clear(); localStorage.setItem('sb_token', s.access_token);
          localStorage.setItem('sb_user', JSON.stringify(s.user)); localStorage.setItem('sesion_activa','true'); }""", s)

    def abre(self, pagina):
        self.p.goto(self.base + "/" + pagina)

    def foto(self, nombre):
        if CAPTURAS:
            self.p.wait_for_timeout(1500)
            Path(CAPTURAS).mkdir(parents=True, exist_ok=True)
            self.p.screenshot(path=f"{CAPTURAS}/{nombre}.png")

    def visible(self, sel):
        return self.p.locator(sel).is_visible()

    def registra(self, correo):
        p = self.p
        p.wait_for_selector("#form-signup", state="visible")
        bien(p.input_value("#s-email") == correo and p.get_attribute("#s-email", "readonly") is not None, "el correo de la invitación está puesto y fijo")
        bien(not p.locator(".bk-seg, .bk-oauth, #form-login").evaluate_all("ns => ns.some(n => n.offsetParent)"), "no se ofrece iniciar sesión ni Google")
        for c, v in (("#s-nombre", "Nora"), ("#s-apellidos", "Prueba"), ("#s-telefono", "4431234567"), ("#s-pass", CLAVE), ("#s-pass2", CLAVE)):
            p.fill(c, v)
        p.check("#s-legal")
        p.click("#btn-signup")
        p.wait_for_selector("#msg.is-ok")

    def confirma(self, correo):
        """La persona toca el enlace del correo de confirmación."""
        uid = next(u["id"] for u in self.m.t["usuarios"] if u["email"] == correo)
        self.sin_confirmar.discard(uid)
        regreso = next(q["redirect_to"] for paso, _, q in reversed(self.auth) if paso in ("signup", "resend"))
        self.p.goto("about:blank")
        self.p.goto(regreso + "#access_token=" + self.sesion(uid)["access_token"] + "&refresh_token=r&type=signup")
        return uid


def equipo_y_errores(nav, base):
    print("Invitar desde Equipo")
    with Escena(nav, base, 1280, 860) as e:
        p = e.p
        e.m.registrar("ana", "ana@prueba.mx")
        for uid, activo in (("beto", True), ("caro", False)):
            e.m.t["usuarios"].append({"id": uid, "email": uid + "@prueba.mx", "nombre": uid})
            e.m.miembro(uid, EMPRESA, activo=activo)
        e.entrar_como("dueno")
        e.abre("equipo.html")
        p.click("#eq-btn-invitar")
        bien(p.locator("#eq-traer-datos").count() == 0 and "su información" not in p.inner_text("#eq-modal"), "ya no existe «Puede entrar con su información»")
        for correo, dice in ((" ANA@prueba.mx ", EXISTE), ("dueno2@prueba.mx", EXISTE), ("beto@prueba.mx", "Esa persona ya está en tu equipo."),
                             ("caro@prueba.mx", "Esa persona está dada de baja en tu equipo. Reactívala desde Equipo.")):
            p.fill("#eq-email", correo)
            p.click("#eq-crear")
            p.wait_for_function("t => document.querySelector('#eq-modal-err').textContent === t && !document.querySelector('#eq-crear').disabled", arg=dice)
            bien(e.visible("#eq-modal-err") and not e.visible("#eq-modal-ok"), f"{correo.strip()} → {dice}")
            if correo.startswith(" ANA"):
                e.foto("1-invitar-correo-con-cuenta")
        bien(not e.m.t["organizacion_invitaciones"], "no se generó ningún enlace")
        p.fill("#eq-email", "nueva@prueba.mx")
        p.click("#eq-crear")
        p.wait_for_selector("#eq-modal-ok", state="visible")
        bien("unirse.html?inv=" in p.inner_text("#eq-ok-link"), "correo nuevo → enlace generado")
        e.m.t["organizacion_invitaciones"][0]["expira_el"] = en(-1)
        p.click("#eq-cerrar-ok")
        viejo = e.m.t["organizacion_invitaciones"][0]["token"]
        p.click("[data-renovar]")
        p.wait_for_selector("[data-copiar]")
        bien(e.m.t["organizacion_invitaciones"][0]["token"] != viejo, "enlace vencido → «Generar otro link» crea uno nuevo")
        bien(not e.errores, f"sin errores de página {e.errores}")


def correo_nuevo(nav, base):
    print("Correo nuevo")
    with Escena(nav, base) as e:
        t = e.invitar("nora@prueba.mx")
        e.abre("unirse.html?inv=" + t)
        e.p.wait_for_url("**/login.html?inv=*")
        e.p.wait_for_selector("#inv-banner.is-on")
        e.foto("2-crear-cuenta")
        e.registra("nora@prueba.mx")
        # Abre la confirmación en otro dispositivo: sin nada guardado.
        e.p.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")
        uid = e.confirma("nora@prueba.mx")
        e.p.wait_for_selector("#un-lista", state="visible")
        e.foto("3-ya-eres-parte")
        bien(e.m.de(uid)["org_id"] == EMPRESA, "al confirmar el correo queda dentro del equipo")
        e.p.wait_for_url("**/index.html")
        bien(e.p.evaluate("localStorage.getItem('inv_pendiente')") is None, "no queda invitación pendiente")


def sin_terminar(nav, base):
    print("Registro sin terminar y enlace vencido")
    with Escena(nav, base) as e:
        t = e.invitar("nora@prueba.mx")
        e.abre("login.html?inv=" + t)
        e.registra("nora@prueba.mx")
        e.m.t["organizacion_invitaciones"][0]["expira_el"] = en(-1)
        e.abre("unirse.html?inv=" + t)
        e.p.wait_for_selector("#un-invalida", state="visible")
        e.foto("4-enlace-vencido")
        bien("venció" in e.p.inner_text("#un-invalida-t"), "el enlace vencido lo dice y no deja seguir")
        e.abre("unirse.html?inv=" + e.invitar("nora@prueba.mx"))
        e.p.wait_for_function("document.querySelector('#form-title')?.textContent === 'Termina tu registro'")
        bien(e.p.get_attribute("#l-email", "readonly") is not None and not e.visible("#form-signup"), "con el enlace nuevo solo pide su contraseña")
        e.foto("5-termina-tu-registro")
        e.p.fill("#l-pass", CLAVE)
        e.p.click("#btn-login")
        e.p.wait_for_selector("#msg.is-err")
        bien("Te enviamos otro enlace" in e.p.inner_text("#msg") and e.auth[-1][0] == "resend", "correo sin confirmar → manda otra confirmación")
        uid = e.confirma("nora@prueba.mx")
        e.p.wait_for_selector("#un-lista", state="visible")
        bien(e.m.de(uid)["org_id"] == EMPRESA, "termina y entra al equipo")


def otra_sesion(nav, base):
    print("Sesión de otra cuenta abierta")
    with Escena(nav, base) as e:
        e.m.registrar("ana", "ana@prueba.mx")
        e.m.t["propiedades"].append({"id": "p1", "user_id": "ana", "org_id": "ind-ana"})
        t = e.invitar("nora@prueba.mx")
        e.entrar_como("ana")
        e.abre("unirse.html?inv=" + t)
        e.p.wait_for_selector("#un-otra", state="visible")
        txt = e.p.inner_text("#un-otra")
        bien("ana@prueba.mx" in txt and "Tu cuenta anterior no cambia" in txt, "pide cerrar sesión y aclara que la cuenta anterior no cambia")
        e.foto("6-otra-sesion")
        e.p.click("#un-btn-cerrar")
        e.p.wait_for_selector("#form-signup", state="visible")
        bien(e.p.evaluate("localStorage.getItem('sb_token')") is None, "cierra la sesión y lleva a crear la cuenta")
        bien(e.m.de("ana")["org_id"] == "ind-ana" and e.m.t["propiedades"][0]["org_id"] == "ind-ana", "la cuenta anterior quedó igual")
        e.entrar_como("ana")
        e.abre("unirse.html?inv=" + t)
        e.p.click("#un-otra [data-seguir]")
        e.p.wait_for_url("**/index.html")
        bien(e.p.evaluate("!!localStorage.getItem('sb_token')"), "también puede seguir en su cuenta actual")
    with Escena(nav, base) as e:
        t = e.invitar("ana@prueba.mx")
        e.m.registrar("ana", "ana@prueba.mx")
        e.entrar_como("ana")
        e.abre("unirse.html?inv=" + t)
        e.p.wait_for_selector("#un-existente", state="visible")
        e.foto("7-correo-ya-tenia-cuenta")
        bien(e.m.de("ana")["org_id"] == "ind-ana", "invitación a un correo que ya tenía cuenta: no entra")
        e.p.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")
        e.abre("login.html?inv=" + t)
        e.p.wait_for_selector("#un-existente", state="visible")
        bien(True, "tampoco entrando directo a login.html con el enlace")


def ventana(nav, base, eleccion):
    boton = {"conservar": "Conservarlos", "equipo": "Ver lo mismo que mis compañeros"}[eleccion]
    print("Ventana única:", boton)
    with Escena(nav, base) as e:
        p = e.p
        for uid in ("prueba", "colega"):
            e.m.t["usuarios"].append({"id": uid, "email": uid + "@prueba.mx"})
            e.m.miembro(uid, EMPRESA)
        fila = {"user_id": "prueba", "org_id": EMPRESA, "nombre": "Rodrigo", "eleccion": None, "aviso_visto_el": None}
        e.m.t["elecciones_datos_empresa"].append(fila)

        def no_sale(uid, pagina="contactos.html"):
            e.entrar_como(uid)
            with p.expect_response("**/org/datos-anteriores"):
                e.abre(pagina)
            p.wait_for_timeout(500)
            bien(p.locator(".bk-datos").count() == 0, f"a {uid} no le sale nada")
        for uid in ("dueno", "colega", "dueno2"):
            no_sale(uid)
        e.entrar_como("prueba")
        e.abre("index.html")
        p.wait_for_selector(".bk-datos")
        bien(p.inner_text("#bk-datos-txt") == VENTANA, "texto exacto")
        bien(p.locator(".bk-datos button").all_inner_texts() == ["Conservarlos", "Ver lo mismo que mis compañeros"], "solo dos botones")
        if eleccion == "equipo":
            e.foto("8-ventana")
        p.keyboard.press("Escape")
        p.mouse.click(5, 5)
        for _ in range(4):
            p.keyboard.press("Tab")
        bien(e.visible(".bk-datos") and p.evaluate("!!document.activeElement.closest('.bk-datos')"), "no se cierra con Escape, clic afuera ni teclado")
        e.abre("contactos.html")
        p.wait_for_selector(".bk-datos")
        bien(fila["eleccion"] is None, "si recarga o cambia de página vuelve a salir")
        p.evaluate("localStorage.setItem('brokr_clientes_cache:x','viejo')")
        with p.expect_navigation():
            p.get_by_role("button", name=boton).click()
        p.wait_for_load_state("load")
        p.wait_for_timeout(700)
        bien(fila["eleccion"] == eleccion and p.locator(".bk-datos").count() == 0, "elección guardada, no vuelve a salir")
        bien(p.evaluate("localStorage.getItem('brokr_clientes_cache:x')") is None, "se borran las copias guardadas en el navegador")
        no_sale("colega")
        if eleccion == "equipo":
            no_sale("dueno")
        else:
            e.entrar_como("dueno")
            e.abre("index.html")
            p.wait_for_selector(".bk-datos")
            bien(p.inner_text("#bk-datos-txt") == AVISO, "el dueño ve el aviso dentro de Cecil")
            e.foto("9-aviso-dueno")
            p.get_by_role("button", name="Entendido").click()
            p.wait_for_selector(".bk-datos", state="detached")
            no_sale("dueno")
        bien(not e.errores, f"sin errores de página {e.errores}")


def main():
    srv, base = h.servir_repo()
    with sync_playwright() as pw:
        nav = pw.chromium.launch(executable_path=os.environ.get("E2E_CHROMIUM"))
        for f in (equipo_y_errores, correo_nuevo, sin_terminar, otra_sesion):
            f(nav, base)
        ventana(nav, base, "conservar")
        ventana(nav, base, "equipo")
        nav.close()
    srv.shutdown()
    print(f"{hechos} comprobaciones OK")


if __name__ == "__main__":
    main()

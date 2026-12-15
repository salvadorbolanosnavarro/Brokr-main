"""Alta automática desde WhatsApp: colegas que comparten inventario.

Casos reales (2026-12-03/04, cuenta navarrodireccionmx@gmail.com):
  * YP (443 102 3624) mandó el texto de una casa en Crucero Mil Cumbres y la IA
    la subió al instante sin fotos, sin colonia y sin m²; las 18 fotos llegaron
    un minuto después y nunca se pegaron.
  * Priscila Fuentes (686 292 2973) mandó un flyer completo (600 m², 5 rec,
    6 baños) y la propiedad quedó sin ciudad, recámaras, baños ni m².
"""
from __future__ import annotations

import asyncio
import io
import re
import unittest
import uuid
from datetime import datetime, timedelta, timezone

from PIL import Image

from routers import whatsapp_alta_colegas as ac
from routers.whatsapp_prospect_brain import _responder_conversacion_core

YO = "f01a2f56-fd43-459a-9704-7c149b6fc06e"
ORG = "41bc8e00-0a77-438b-9fc9-36089d7d8490"
OTRO = "ed60b048-4396-4932-b326-c44d0b789195"
T0 = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)

FLYER_TRES_MARIAS = (
    "🏡 RESIDENCIA DE LUJO EN VENTA | LINDAVISTA TRES MARÍAS\n✨ $14,500,000 MXN ✨\n"
    "📍 Linda Vista, Tres Marías, Morelia\n600 m² de construcción | 5 recámaras | 6 baños | Alberca\n"
    "686-292-29-73")
TEXTO_MIL_CUMBRES = (
    "Casa en Venta\nCerca del Crucero Mil Cumbres Morelia\n\nCochera para 1 auto\nSala\nComedor\n"
    "2 habitaciones en planta baja\nPlanta Alta\n3 habitaciones\nUn baño completo\n\n"
    "Precio de Venta $2,600,000")


def _png(semilla: int) -> bytes:
    """Imagen distinta por semilla (para que el dHash distinga fotos)."""
    img = Image.new("L", (32, 32))
    img.putdata([((x * (semilla + 3) + y * (semilla * 7 + 1)) * 37) % 256 for y in range(32) for x in range(32)])
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


class _DB:
    """Supabase en memoria con los filtros de PostgREST que usa el módulo."""

    def __init__(self):
        self.t: dict[str, list[dict]] = {}

    def _ok(self, fila: dict, k: str, v: str) -> bool:
        if k in ("select", "order", "limit", "offset"):
            return True
        if k == "and":
            for cond in v.strip("()").split(","):
                campo, op, val = cond.split(".", 2)
                if not self._ok(fila, campo, f"{op}.{val}"):
                    return False
            return True
        op, val = v.split(".", 1)
        actual = fila.get(k)
        if op == "eq":
            return str(actual).lower() == val.lower() if isinstance(actual, bool) else str(actual) == val
        if op == "in":
            return str(actual) in val.strip("()").split(",")
        if actual is None:
            return False
        try:
            a, b = float(actual), float(val)
        except (TypeError, ValueError):
            a, b = str(actual), val
        return {"lte": a <= b, "gte": a >= b, "lt": a < b, "gt": a > b}[op]

    def filtrar(self, tabla, params):
        filas = [f for f in self.t.get(tabla, []) if all(self._ok(f, k, v) for k, v in params.items())]
        orden = params.get("order", "")
        if orden:
            campo, _, sentido = orden.partition(".")
            filas.sort(key=lambda f: str(f.get(campo) or ""), reverse=sentido == "desc")
        if "limit" in params:
            filas = filas[: int(params["limit"])]
        return filas

    async def get(self, tabla, params):
        return [dict(f) for f in self.filtrar(tabla, params)]

    async def post(self, tabla, fila):
        fila = dict(fila)
        fila.setdefault("id", str(uuid.uuid4()))
        self.t.setdefault(tabla, []).append(fila)
        return [dict(fila)]

    async def patch(self, tabla, params, cambios):
        filas = self.filtrar(tabla, {k: v for k, v in params.items() if k not in ("order", "limit")})
        for f in filas:
            f.update(cambios)
        return [dict(f) for f in filas]

    async def delete(self, tabla, params):
        quitar = self.filtrar(tabla, params)
        self.t[tabla] = [f for f in self.t.get(tabla, []) if f not in quitar]
        return True


class _Mundo:
    def __init__(self, flag=True):
        self.db = _DB()
        self.ahora = T0
        self.enviados: list[tuple[str, str]] = []
        self.pushes: list[tuple[str, str, dict]] = []
        self.notas: list[str] = []
        self.medios: dict[str, bytes] = {}
        self.publicas: dict[str, bytes] = {}
        self.respuestas_vision: list[list[dict]] = []
        self.llamadas_vision: list[tuple[list, dict, list]] = []
        self.vision_user_ids: list = []
        self.db.t["wa2_cuenta_flags"] = [{"user_id": YO, "auto_alta_colegas": flag},
                                         {"user_id": OTRO, "auto_alta_colegas": False}]
        self.numero = {"id": "num1", "user_id": YO}
        self.db.t["wa2_numeros"] = [dict(self.numero, access_token="x")]
        self.deps = ac.Deps(
            sb_get=self.db.get, sb_post=self.db.post, sb_patch=self.db.patch, sb_delete=self.db.delete,
            enviar_push=self._push, wa_send_text=self._send, guardar_mensaje=self._guardar,
            guardar_nota=self._nota, descargar_medio=self._medio, descargar_foto_publica=self._publica,
            publicar_foto=self._publicar, extraer=self._vision,
            get_org_context=self._org, now=lambda: self.ahora,
            hora_local=lambda: self.ahora - timedelta(hours=6))

    # ── fakes ────────────────────────────────────────────────────────────
    async def _push(self, uid, titulo, cuerpo, datos=None):
        self.pushes.append((titulo, cuerpo, datos or {}))

    async def _send(self, numero, wa_id, texto):
        self.enviados.append((wa_id, texto))
        return f"wamid.{len(self.enviados)}"

    async def _guardar(self, *a, **k):
        return None

    async def _nota(self, uid, cid, conv, texto):
        self.notas.append(texto)

    async def _medio(self, ruta):
        return self.medios.get(ruta)

    async def _publica(self, url):
        return self.publicas.get(url)

    async def _publicar(self, ruta):
        if ruta not in self.medios:
            return None
        url = f"https://x.supabase.co/storage/v1/object/public/fotos-propiedades/{uuid.uuid4().hex}.jpg"
        self.publicas[url] = self.medios[ruta]
        return url

    async def _vision(self, mensajes, imagenes, pendientes, user_id=None):
        self.llamadas_vision.append((mensajes, imagenes, pendientes))
        self.vision_user_ids.append(user_id)
        return self.respuestas_vision.pop(0) if self.respuestas_vision else []

    async def _org(self, uid):
        return {"org_id": ORG}

    # ── escenario ────────────────────────────────────────────────────────
    def colega(self, wa_id, perfil, crm=None):
        cid = f"wc-{wa_id}"
        conv = f"conv-{wa_id}"
        self.db.t.setdefault("wa2_contactos", []).append({
            "id": cid, "wa_id": wa_id, "nombre": perfil, "name_source": "whatsapp_profile",
            "contacto_crm_id": crm["id"] if crm else None})
        if crm:
            self.db.t.setdefault("contactos", []).append(crm)
        self.db.t.setdefault("wa2_conversaciones", []).append({"id": conv, "last_inbound_at": None})
        return cid, conv

    def llega(self, wa_id, texto, foto=False, semilla=0):
        cid, conv = f"wc-{wa_id}", f"conv-{wa_id}"
        wamid = f"wamid.in.{uuid.uuid4().hex[:8]}"
        ruta = None
        if foto:
            ruta = f"{YO}/{conv}/{wamid}.jpg"
            self.medios[ruta] = _png(semilla)
        self.db.t.setdefault("wa2_mensajes", []).append({
            "id": str(uuid.uuid4()), "wa_message_id": wamid, "conversacion_id": conv, "direction": "in",
            "body": texto, "media_path": ruta, "created_at": self.ahora.isoformat()})
        for c in self.db.t["wa2_conversaciones"]:
            if c["id"] == conv:
                c["last_inbound_at"] = self.ahora.isoformat()
        item = {"numero": self.numero, "contacto_id": cid, "conversacion_id": conv, "wa_id": wa_id,
                "texto": texto, "wa_message_id": wamid, "es_asesor": False}
        self.ahora += timedelta(seconds=5)
        return asyncio.run(ac.capturar_mensaje(item, self.deps))

    def pasan(self, minutos):
        self.ahora += timedelta(minutes=minutos)
        return asyncio.run(ac.procesar_tandas_listas(self.deps))

    def propiedades(self):
        return self.db.t.get("propiedades", [])

    def borradores(self):
        return self.db.t.get("wa2_borradores_propiedad", [])


def _casa_mil_cumbres(fotos, **extra):
    d = {"borrador_id": None, "operacion": "venta", "tipo": "casa", "precio": 2600000, "moneda": "MXN",
         "colonia": "Lomas del Punhuato", "ciudad": "Morelia", "recamaras": 5, "banos": 3,
         "m2_construccion": 180, "m2_terreno": 120,
         "descripcion": "Casa de dos plantas más sótano cerca del Crucero Mil Cumbres. Informes 443 102 3624 con YP",
         "comision": None, "condiciones": None, "fotos": fotos, "fichas": []}
    d.update(extra)
    return d


class ReglasPuras(unittest.TestCase):
    def test_formatos_del_equipo(self):
        self.assertEqual(ac.fecha_corta(datetime(2026, 12, 4)), "4dic26")
        self.assertEqual(ac.telefono_legible("5214431023624"), "443 102 3624")
        self.assertEqual(ac.telefono_legible("524431023624"), "443 102 3624")
        notas = ac.notas_de_alta(datetime(2026, 12, 4), "YP", "443 102 3624", "50%", "Solo crédito bancario")
        self.assertEqual(notas, "4dic26: CeciliA \n*Corredor: YP - 443 102 3624\n"
                                "*Comisión compartida: 50%\n*Condiciones: Solo crédito bancario")

    def test_nombre_nunca_del_texto(self):
        crm = {"nombre": "PRISCILA FUENTES", "tipo": "colega"}
        self.assertEqual(ac.nombre_del_colega(crm, {"nombre": "Pris", "name_source": "crm"}), "PRISCILA FUENTES")
        self.assertEqual(ac.nombre_del_colega(None, {"nombre": "Juan Inmuebles",
                                                     "name_source": "whatsapp_profile"}), "Juan Inmuebles")
        # Un nombre que "se presentó" en el texto no cuenta.
        self.assertEqual(ac.nombre_del_colega(None, {"nombre": "Agustin Arriaga",
                                                     "name_source": "self_reported"}), "")

    def test_comprador_no_es_oferta(self):
        self.assertFalse(ac.parece_propiedad_compartida(
            "Solicitamos casa en venta en Tres Marías, presupuesto desde $9'000,000 hasta $14'000,000"))
        self.assertFalse(ac.parece_propiedad_compartida("busco casa en venta de 2 millones"))
        self.assertTrue(ac.parece_propiedad_compartida(TEXTO_MIL_CUMBRES))
        self.assertTrue(ac.parece_propiedad_compartida(FLYER_TRES_MARIAS))

    def test_faltantes_terreno_y_casa(self):
        terreno = {"operacion": "venta", "tipo": "terreno", "precio": 900000, "colonia": "Tenencia Morelos",
                   "ciudad": "Morelia", "m2_terreno": 250}
        self.assertEqual(ac.faltantes(terreno, 5, "Ana", "443 000 0000"), [])
        casa = {"operacion": "venta", "tipo": "casa", "precio": 2600000, "ciudad": "Morelia", "recamaras": 5,
                "banos": 3}
        self.assertEqual(ac.faltantes(casa, 18, "YP", "443 102 3624"),
                         ["la colonia", "los m² de construcción"])
        self.assertEqual(ac.mensaje_faltantes([(casa, ["la colonia", "los m² de construcción"])]),
                         "¡Gracias por compartirla! Para poder ofrecérsela a mi cliente me faltan la colonia "
                         "y los m² de construcción. ¿Me los pasas?")

    def test_descripcion_publica_sin_telefonos_ni_nombre(self):
        limpia = ac.limpiar_descripcion("Casa con alberca. Informes 443 102 3624 con Priscila Fuentes",
                                        "Priscila Fuentes")
        self.assertNotRegex(limpia, r"\d{3}")
        self.assertNotIn("Priscila", limpia)


class AltaColegas(unittest.TestCase):
    def test_flag_apagado_no_hace_nada(self):
        m = _Mundo(flag=False)
        m.colega("5214431023624", "YP")
        self.assertFalse(m.llega("5214431023624", TEXTO_MIL_CUMBRES))
        m.pasan(20)
        self.assertEqual(m.propiedades(), [])
        self.assertEqual(m.db.t.get("wa2_alta_tandas", []), [])

    def test_fotos_primero_y_texto_despues(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        for i in range(6):                       # fotos sueltas: tanda tentativa
            self.assertTrue(m.llega("5214431023624", "[foto] Cocina amplia", foto=True, semilla=i))
        self.assertTrue(m.db.t["wa2_alta_tandas"][0]["tentativa"])
        self.assertTrue(m.llega("5214431023624", TEXTO_MIL_CUMBRES + "\nLomas del Punhuato, 180 m2 const"))
        self.assertFalse(m.db.t["wa2_alta_tandas"][0]["tentativa"])
        # A los 10 minutos todavía no se evalúa nada.
        self.assertEqual(m.pasan(10), 0)
        self.assertEqual(m.llamadas_vision, [])
        m.respuestas_vision.append([_casa_mil_cumbres([1, 2, 3, 4, 5, 6])])
        self.assertEqual(m.pasan(6), 1)
        mensajes, imagenes, _ = m.llamadas_vision[0]
        self.assertEqual(len(mensajes), 7)
        self.assertEqual(sorted(imagenes), [1, 2, 3, 4, 5, 6])

        (p,) = m.propiedades()
        self.assertEqual(p["estatus"], "ajena")
        self.assertEqual(p["user_id"], YO)
        self.assertEqual(p["org_id"], ORG)
        self.assertEqual(len(p["fotos"]), 6)
        self.assertTrue(all("fotos-propiedades" in u for u in p["fotos"]))
        self.assertEqual(p["notas"], "4dic26: CeciliA \n*Corredor: YP - 443 102 3624")
        self.assertEqual(p["descripcion_privada"], "Alta automática desde WhatsApp. Datos de tercero sin verificar.")
        self.assertNotIn("443", p["descripcion"])
        self.assertNotIn("YP", p["descripcion"])
        # El colega quedó en el CRM como colega/asesor externo.
        (crm,) = m.db.t["contactos"]
        self.assertEqual(crm["tipo"], "colega")
        self.assertEqual(crm["telefono"], "4431023624")
        titulo, _, datos = m.pushes[-1]
        self.assertEqual(titulo, "CeciliA dio de alta: Casa en venta en Lomas del Punhuato, $2,600,000, de YP")
        self.assertEqual(datos, {"tipo": "propiedad", "propiedad_id": p["id"]})
        self.assertIn(f"propiedades.html?id={p['id']}", m.notas[-1])
        # Completa: no se le pregunta nada, solo se le agradece (sin "alta").
        self.assertEqual(m.enviados, [("5214431023624", "Perfecto, con esto ya se la puedo compartir a mi "
                                                        "cliente. ¡Gracias!")])

    def test_cliente_que_manda_foto_y_pregunta_se_suelta(self):
        m = _Mundo()
        m.colega("5214430000001", "Cliente")
        self.assertTrue(m.llega("5214430000001", "[foto] Fachada", foto=True))
        self.assertFalse(m.llega("5214430000001", "¿Esta casa la tienes? busco algo así"))
        self.assertEqual(m.db.t["wa2_alta_tandas"][0]["estado"], "descartada")

    def test_dos_propiedades_en_la_misma_tanda(self):
        m = _Mundo()
        m.colega("5216862922973", "Pris", crm={"id": "c_1", "nombre": "PRISCILA FUENTES", "tipo": "colega",
                                               "etiquetas": []})
        m.llega("5216862922973", FLYER_TRES_MARIAS)
        for i in range(5):
            m.llega("5216862922973", "[foto] Alberca", foto=True, semilla=i)
        m.llega("5216862922973", "Y este depa en renta, Félix Ireta $18,000, 2 rec 2 baños 90 m2, comparto 50%")
        for i in range(5):
            m.llega("5216862922973", "[foto] Sala", foto=True, semilla=10 + i)
        casa = {"operacion": "venta", "tipo": "casa", "precio": 14500000, "colonia": "Tres Marías",
                "ciudad": "Morelia", "recamaras": 5, "banos": 6, "m2_construccion": 600,
                "descripcion": "Residencia de lujo con alberca y rooftop.", "fotos": [1, 2, 3, 4, 5], "fichas": []}
        depa = {"operacion": "renta", "tipo": "departamento", "precio": 18000, "colonia": "Félix Ireta",
                "ciudad": "Morelia", "recamaras": 2, "banos": 2, "m2_construccion": 90, "comision": "50%",
                "descripcion": "Departamento luminoso.", "fotos": [6, 7, 8, 9, 10], "fichas": []}
        m.respuestas_vision.append([casa, depa])
        m.pasan(16)
        props = m.propiedades()
        self.assertEqual(len(props), 2)
        self.assertEqual({p["operacion"] for p in props}, {"venta", "renta"})
        d = next(p for p in props if p["operacion"] == "renta")
        self.assertTrue(d["comision_compartida"])
        self.assertEqual(d["condiciones_compartir"], "50%")
        self.assertEqual(d["notas"].splitlines()[1:], ["*Corredor: PRISCILA FUENTES - 686 292 2973",
                                                       "*Comisión compartida: 50%"])
        self.assertEqual(len({tuple(p["fotos"]) for p in props}), 2)

    def test_sin_fotos_no_sube_y_pide_fotos_una_sola_vez(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        m.respuestas_vision.append([_casa_mil_cumbres([])])
        m.pasan(16)
        self.assertEqual(m.propiedades(), [])
        (b,) = m.borradores()
        self.assertEqual(b["estado"], "pendiente")
        self.assertEqual(m.enviados, [("5214431023624", "¡Gracias por compartirla! Para poder ofrecérsela a mi "
                                                        "cliente me faltan fotos (al menos 5). ¿Me las pasas?")])
        # Contesta con otra cosa que no completa: no se le vuelve a preguntar.
        m.llega("5214431023624", "Ahorita te las busco")
        m.respuestas_vision.append([{"borrador_id": b["id"]}])
        m.pasan(16)
        self.assertEqual(len(m.enviados), 1)
        # Manda las fotos: el borrador se completa y sube (y se le agradece).
        for i in range(5):
            m.llega("5214431023624", "[foto] Recámara", foto=True, semilla=i)
        m.respuestas_vision.append([{"borrador_id": b["id"], "fotos": [1, 2, 3, 4, 5], "fichas": []}])
        m.pasan(16)
        (p,) = m.propiedades()
        self.assertEqual(len(p["fotos"]), 5)
        self.assertEqual(m.borradores()[0]["estado"], "creada")
        # Y a las 72 h ya no hay nada vencido que avisar.
        m.ahora += timedelta(hours=73)
        self.assertEqual(asyncio.run(ac.revisar_vencidos(m.deps)), 0)

    def test_pendiente_72h_pasa_a_por_completar(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        m.respuestas_vision.append([_casa_mil_cumbres([], colonia=None, m2_construccion=None, m2_terreno=None)])
        m.pasan(16)
        self.assertIn("la colonia", m.enviados[0][1])
        m.ahora += timedelta(hours=73)
        self.assertEqual(asyncio.run(ac.revisar_vencidos(m.deps)), 1)
        self.assertEqual(m.borradores()[0]["estado"], "por_completar")
        self.assertEqual(m.pushes[-1][2], {"tipo": "colegas_pendientes"})

    def test_flyer_en_imagen_con_todos_los_datos_sube(self):
        m = _Mundo()
        m.colega("5216862922973", "Pris", crm={"id": "c_1", "nombre": "PRISCILA FUENTES", "tipo": "comprador",
                                               "etiquetas": ["WhatsApp 2.0"]})
        m.llega("5216862922973", "[foto] Flyer con texto: RESIDENCIA DE LUJO EN VENTA", foto=True, semilla=99)
        for i in range(5):
            m.llega("5216862922973", "[foto] Alberca", foto=True, semilla=i)
        m.respuestas_vision.append([{
            "operacion": "venta", "tipo": "casa", "precio": 14500000, "colonia": "Tres Marías",
            "ciudad": "Morelia", "recamaras": 5, "banos": 6, "m2_construccion": 600,
            "descripcion": "Residencia de lujo. Informes 686-292-29-73", "fotos": [1, 2, 3, 4, 5, 6],
            "fichas": [1]}])
        m.pasan(16)
        (p,) = m.propiedades()
        self.assertEqual(len(p["fotos"]), 5)       # el flyer (con el teléfono) no es foto pública
        self.assertEqual((p["ciudad"], p["recamaras"], p["banos"], p["m2_construccion"]), ("Morelia", 5, 6, 600))
        self.assertNotIn("686", p["descripcion"])
        self.assertEqual(m.db.t["contactos"][0]["tipo"], "colega")   # era "comprador" automático

    def test_misma_propiedad_de_dos_colegas_no_duplica(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.colega("5214439998877", "Luis Bienes Raíces")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        for i in range(5):
            m.llega("5214431023624", "[foto]", foto=True, semilla=i)
        m.respuestas_vision.append([_casa_mil_cumbres([1, 2, 3, 4, 5])])
        m.pasan(16)
        self.assertEqual(len(m.propiedades()), 1)

        m.llega("5214439998877", "Casa en venta Lomas del Punhuato $2,650,000, 5 rec 3 baños 180 m2")
        for i in range(5):
            m.llega("5214439998877", "[foto]", foto=True, semilla=i)
        m.respuestas_vision.append([_casa_mil_cumbres([1, 2, 3, 4, 5], precio=2650000)])
        m.pasan(16)
        (p,) = m.propiedades()
        self.assertEqual(p["notas"].splitlines()[-1], "*Corredor adicional: Luis Bienes Raíces - 443 999 8877")
        self.assertEqual(m.borradores()[-1]["estado"], "duplicada")
        self.assertIn("también compartió una que ya tienes", m.pushes[-1][0])

    def test_duplicado_por_fotos_aunque_cambie_la_colonia(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.colega("5214439998877", "Luis")
        for wa, colonia in (("5214431023624", "Lomas del Punhuato"), ("5214439998877", "Punhuato")):
            for i in range(5):
                m.llega(wa, "[foto]", foto=True, semilla=i)
            m.llega(wa, TEXTO_MIL_CUMBRES)
            m.respuestas_vision.append([_casa_mil_cumbres([1, 2, 3, 4, 5], colonia=colonia + " Sur"
                                                          if wa.endswith("77") else colonia,
                                                          m2_construccion=None if wa.endswith("77") else 180)])
            m.pasan(16)
        self.assertEqual(len(m.propiedades()), 1)


class CiudadDeLaCuenta(unittest.TestCase):
    def test_nunca_pregunta_la_ciudad_si_la_cuenta_tiene_una(self):
        m = _Mundo()
        m.db.t["wa2_cuenta_flags"][0]["ciudad_default"] = "Morelia"
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        for i in range(5):
            m.llega("5214431023624", "[foto]", foto=True, semilla=i)
        m.respuestas_vision.append([_casa_mil_cumbres([1, 2, 3, 4, 5], ciudad=None)])
        m.pasan(16)
        (p,) = m.propiedades()
        self.assertEqual(p["ciudad"], "Morelia")
        self.assertFalse(any("ciudad" in t for _, t in m.enviados))

    def test_morelia_michoacan_queda_en_morelia_y_otra_ciudad_se_respeta(self):
        self.assertEqual(ac.con_ciudad_de_la_cuenta({"ciudad": "Morelia, Michoacán"}, "Morelia")["ciudad"],
                         "Morelia")
        self.assertEqual(ac.con_ciudad_de_la_cuenta({"ciudad": "Ixtapa Zihuatanejo"}, "Morelia")["ciudad"],
                         "Ixtapa Zihuatanejo")
        self.assertIn("la ciudad", ac.faltantes(ac.con_ciudad_de_la_cuenta({}, None), 5, "YP", "443"))

    def test_borrador_que_solo_esperaba_la_ciudad_se_sube_solo(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        for i in range(5):
            m.llega("5214431023624", "[foto]", foto=True, semilla=i)
        m.respuestas_vision.append([_casa_mil_cumbres([1, 2, 3, 4, 5], ciudad=None)])
        m.pasan(16)
        self.assertEqual(m.borradores()[0]["faltantes"], ["la ciudad"])
        m.db.t["wa2_cuenta_flags"][0]["ciudad_default"] = "Morelia"
        r = asyncio.run(ac.revisar_pendientes(m.deps))
        self.assertEqual(len(r["creadas"]), 1)
        self.assertEqual(m.propiedades()[0]["ciudad"], "Morelia")
        self.assertEqual(m.borradores()[0]["estado"], "creada")


class ElAsesorLaSubioPorSuCuenta(unittest.TestCase):
    def _pendiente(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        m.respuestas_vision.append([_casa_mil_cumbres([])])
        m.pasan(16)
        self.assertEqual(len(m.enviados), 1)          # pidió las fotos una vez
        return m

    def test_cecilia_deja_de_pedir_y_no_la_sube(self):
        m = self._pendiente()
        m.ahora += timedelta(hours=2)
        m.db.t["propiedades"] = [{"id": "mia", "user_id": YO, "org_id": ORG, "tipo": "casa", "precio": 2600000,
                                  "colonia": "Lomas del Punhuato", "m2_construccion": 180, "fotos": [],
                                  "notas": "Subida a mano", "titulo": "Casa Punhuato",
                                  "created_at": m.ahora.isoformat()}]
        m.ahora += timedelta(minutes=5)
        r = asyncio.run(ac.revisar_pendientes(m.deps))
        self.assertEqual(r["ya_subidas"], ["mia"])
        (b,) = m.borradores()
        self.assertEqual((b["estado"], b["propiedad_id"], b["faltantes"]), ("creada", "mia", []))
        self.assertIn("*Corredor: YP - 443 102 3624", m.propiedades()[0]["notas"])
        # El colega manda las fotos después: no se crea otra, no se le pregunta nada y no hay aviso.
        enviados, pushes = len(m.enviados), len(m.pushes)
        for i in range(5):
            m.llega("5214431023624", "[foto]", foto=True, semilla=i)
        m.respuestas_vision.append([_casa_mil_cumbres([1, 2, 3, 4, 5])])
        m.pasan(16)
        self.assertEqual(len(m.propiedades()), 1)
        self.assertEqual(len(m.pushes), pushes)
        self.assertTrue(all("falta" not in t for _, t in m.enviados[enviados:]))
        # Y a las 72 h no aparece en "por completar".
        m.ahora += timedelta(hours=73)
        self.assertEqual(asyncio.run(ac.revisar_vencidos(m.deps)), 0)

    def test_una_propiedad_vieja_parecida_no_la_cierra(self):
        m = self._pendiente()
        m.db.t["propiedades"] = [{"id": "vieja", "user_id": YO, "org_id": ORG, "tipo": "casa", "precio": 2600000,
                                  "colonia": "Otra colonia", "m2_construccion": 90, "fotos": [], "notas": "",
                                  "created_at": (T0 - timedelta(days=30)).isoformat()}]
        r = asyncio.run(ac.revisar_pendientes(m.deps))
        self.assertEqual(r["ya_subidas"], [])
        self.assertEqual(m.borradores()[0]["estado"], "pendiente")


class PreguntaElNombre(unittest.TestCase):
    def test_con_quien_tengo_el_gusto(self):
        casa = {"tipo": "casa", "colonia": "Altozano"}
        self.assertEqual(ac.mensaje_faltantes([(casa, ["tu nombre"])]),
                         "¡Gracias por compartirla! ¿Con quién tengo el gusto?")
        self.assertEqual(ac.mensaje_faltantes([(casa, ["los m² de construcción", "tu nombre"])]),
                         "¡Gracias por compartirla! Para poder ofrecérsela a mi cliente me faltan los m² de "
                         "construcción. ¿Me los pasas? ¿Con quién tengo el gusto?")
        dos = ac.mensaje_faltantes([(casa, ["las recámaras", "tu nombre"]),
                                    ({"tipo": "terreno", "colonia": "Jesús del Monte"}, ["el precio", "tu nombre"])])
        self.assertEqual(dos.count("tengo el gusto"), 1)
        self.assertNotIn("tu nombre", dos)


class IAProspectosYaNoCrea(unittest.TestCase):
    def test_registrar_inmueble_no_crea_propiedad(self):
        creadas, tandas, posts = [], [], []

        async def _get(tabla, params):
            if tabla == "wa2_conversaciones":
                return [{"id": "conv1", "ai_enabled": True, "ia_modo": "auto"}]
            if tabla == "wa2_contactos":
                return [{"id": "wc1", "nombre": "YP", "name_source": "whatsapp_profile"}]
            return []

        async def _post(tabla, fila):
            posts.append(tabla)
            return [fila]

        async def _alta(*a, **k):
            creadas.append(a)
            return "nuevo"

        async def _tanda(item):
            tandas.append(item["conversacion_id"])

        async def _nada(*a, **k):
            return None

        async def _responde(*a, **k):
            return {"reply": "Gracias", "accion": {"tipo": "registrar_inmueble", "datos": {"tipo": "casa"}}}

        async def _entren(*a):
            return {"activo": True}

        async def _perfil(*a):
            return {"nombre": "Chava", "zona": ""}

        item = {"conversacion_id": "conv1", "contacto_id": "wc1", "wa_id": "5214431023624",
                "texto": TEXTO_MIL_CUMBRES, "wa_message_id": "w1"}
        asyncio.run(_responder_conversacion_core(
            item, {"id": "num1"}, YO, sb_get=_get, _entrenamiento_de=_entren, _parse_ts=lambda v: None,
            datetime=datetime, timezone=timezone, sb_patch=_nada, _ia_decide=lambda *a: True,
            _en_horario=lambda *a: True, _wa_marcar_leido=_nada, _wa_send_text=_nada, _guardar_mensaje=_nada,
            enviar_push=_nada, WA2_TOPE_IA=40, HISTORY_LIMIT=20, _perfil_agente=_perfil,
            recepcion2_responde=_responde, _now=lambda: T0.isoformat(), _sincronizar_contacto_crm=_nada,
            _parsear_presupuesto=lambda t: None, _buscar_inmuebles=_nada, asyncio=asyncio,
            _generar_ficha_pdf=_nada, _propiedad_para_ficha=lambda p: p, _texto_inmueble=str,
            _wa_send_document_link=_nada, _resolver_inmueble_id=lambda *a: None, sb_post=_post,
            _fecha_hora_utc_iso=_nada, _construir_ics=_nada, _wa_send_document=_nada, _alta_inmueble=_alta,
            log=None, _money=str, _abrir_tanda_alta=_tanda))
        self.assertEqual(creadas, [])
        self.assertNotIn("propiedades", posts)
        self.assertEqual(tandas, ["conv1"])


class VisionArmaLaPeticion(unittest.TestCase):
    def test_manda_imagenes_y_lee_json(self):
        enviado = {}

        class _Resp:
            status_code = 200
            text = ""

            def json(self):
                return {"content": [{"type": "text", "text": '{"propiedades":[{"tipo":"casa","fotos":[1]}]}'}]}

        class _Cliente:
            def __init__(self, timeout):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers, json):
                enviado.update(json)
                enviado["_headers"] = headers
                return _Resp()

        class _Httpx:
            AsyncClient = _Cliente

        mensajes = [{"body": "[foto] ficha", "_imagen": 1}, {"body": "Casa en venta $2,600,000"}]
        llave = {"user_id": YO, "proveedor": "anthropic", "llave": "sk-ant-suya", "modelo": "claude-sonnet-4-6"}
        props = asyncio.run(ac.extraer_con_vision(mensajes, {1: _png(1)}, [], httpx=_Httpx, llave=llave))
        self.assertEqual(props, [{"tipo": "casa", "fotos": [1]}])
        tipos = [b["type"] for b in enviado["messages"][0]["content"]]
        self.assertIn("image", tipos)
        self.assertEqual(enviado["model"], "claude-sonnet-4-6")
        self.assertEqual(enviado["_headers"]["x-api-key"], "sk-ant-suya")


if __name__ == "__main__":
    unittest.main()

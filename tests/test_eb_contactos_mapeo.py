"""Contactos de EasyBroker → Cecil: estatus → etapa/tipo, fecha de alta y agente."""
from __future__ import annotations

import unittest

from core.eb_contactos import fila_nueva, mapear_contacto, mapear_estatus, parche_existente, resolver_agente

MAPA = {"por_email": {"marketing@gruponavarro.mx": "u-salva"}, "por_nombre": {"nora navarro": "u-nora"},
        "_nrm": lambda t: " ".join(str(t or "").lower().split())}


class Estatus(unittest.TestCase):
    def test_tabla_completa(self):
        esperado = {
            "Nuevo": ("", "nuevo"), "Contactado": ("", "contactado"), "Activo": ("", "activo"),
            "Futuro": ("", "futuro"), "Cerrado": ("", "cerrado"), "Descartado": ("", "descartado"),
            "Basura": ("", "spam"),
            "Propietario": ("arrendador", None), "Agente": ("colega", None), "Valuador": ("valuador", None),
            "Jurídico": ("juridico", None), "Juridico": ("juridico", None),
            "Otros": ("otro", "nuevo"), "Sin estatus": ("otro", "nuevo"), None: ("otro", "nuevo"),
        }
        for eb, cecil in esperado.items():
            self.assertEqual(mapear_estatus(eb), cecil, eb)

    def test_estatus_inventado_no_se_pierde(self):
        self.assertEqual(mapear_estatus("VIP Torre"), ("otro", "nuevo"))
        self.assertEqual(mapear_contacto({"id": 1, "status": "VIP Torre", "full_name": "x"})["eb_estatus"], "VIP Torre")


class Contacto(unittest.TestCase):
    DET = {"id": 22600427, "full_name": "Adrián García", "status": "Contactado",
           "phones": [{"type": "Mobile", "phone": "+524434910934"}], "emails": [{"email": "A@X.MX"}],
           "created_at": "2026-12-21T10:00:00-06:00", "generated_at": "2026-12-20T13:26:34-06:00",
           "agent": {"email": "Marketing@GrupoNavarro.mx", "full_name": "Salvador Bolaños Navarro"}}

    def test_generated_at_es_la_fecha_de_alta_y_agente_por_correo(self):
        m = mapear_contacto(self.DET)
        self.assertEqual(m["fecha_alta"], "2026-12-20T13:26:34-06:00")
        self.assertEqual((m["eb_id"], m["eb_estatus"], m["estatus"], m["email"]), ("22600427", "Contactado", "contactado", "a@x.mx"))
        uid = resolver_agente(self.DET, MAPA)
        self.assertEqual(uid, "u-salva")
        f = fila_nueva(m, org_id="o1", user_id="u-yo", agente_uid=uid, ahora="2026-12-21T00:00:00", contacto_id="c1")
        self.assertEqual((f["created_at"], f["user_id"], f["asignado_a"], f["tipo"], f["estatus"]),
                         ("2026-12-20T13:26:34-06:00", "u-salva", "u-salva", "otro", "contactado"))
        self.assertNotIn("fecha_alta", f)

    def test_sin_generated_at_usa_created_at_y_agente_del_conector(self):
        c = {"id": 5, "full_name": "Y", "status": "Propietario", "created_at": "2024-01-01T00:00:00-06:00",
             "assigned_to": {"name": "Nora Navarro", "email": None}}
        m = mapear_contacto(c)
        self.assertEqual((m["fecha_alta"], m["tipo"], m["estatus"]), ("2024-01-01T00:00:00-06:00", "arrendador", ""))
        self.assertEqual(resolver_agente(c, MAPA), "u-nora")
        f = fila_nueva(m, org_id="o1", user_id="u-yo", agente_uid=None, ahora="t", contacto_id="c2")
        self.assertEqual((f["tipo"], f["user_id"]), ("arrendador", "u-yo"))
        self.assertNotIn("estatus", f)

    def test_solo_los_clientes_vivos_y_cerrados_entran_al_pipeline(self):
        def entra(status):
            m = mapear_contacto({"id": 1, "full_name": "Z", "status": status})
            return fila_nueva(m, org_id="o1", user_id="u", agente_uid=None, ahora="t", contacto_id="c")["es_potencial"]
        for s in ("Nuevo", "Contactado", "Activo", "Futuro", "Cerrado"):
            self.assertIs(entra(s), True, s)
        for s in ("Descartado", "Basura", "Propietario", "Agente", "Valuador", "Jurídico", "Otros", None, "Inventado"):
            self.assertIs(entra(s), False, s)


class Parche(unittest.TestCase):
    def test_no_pisa_lo_trabajado_y_adelanta_la_fecha(self):
        prev = {"id": "c1", "nombre": "Ya", "tipo": "otro", "estatus": "activo", "asignado_a": "u-x",
                "created_at": "2026-12-20T20:00:00+00:00", "etiquetas": ["vip"]}
        m = mapear_contacto({"id": 9, "full_name": "Otro", "status": "Propietario", "tags": ["dueño"],
                             "generated_at": "2026-12-20T13:00:00-06:00"})
        p = parche_existente(prev, m, "u-salva", "ahora")
        self.assertEqual(p["tipo"], "arrendador")          # el «otro» genérico se corrige
        self.assertNotIn("estatus", p)                     # la etapa trabajada se respeta
        self.assertNotIn("nombre", p)
        self.assertNotIn("asignado_a", p)
        self.assertEqual(p["etiquetas"], ["vip", "dueño"])
        self.assertEqual((p["eb_id"], p["eb_estatus"]), ("9", "Propietario"))
        self.assertEqual(p["created_at"], "2026-12-20T13:00:00-06:00")  # 19:00Z < 20:00Z

    def test_el_nombre_de_easybroker_manda_sobre_el_de_whatsapp(self):
        def queda(actual, eb, **extra):
            prev = {"id": "c1", "nombre": actual, "etiquetas": ["WhatsApp 2.0"], **extra}
            return parche_existente(prev, mapear_contacto({"id": 9, "full_name": eb, "status": "Propietario"}), None, "t").get("nombre", actual)
        self.assertEqual(queda("ALE VEGA", "Alejandra Vega Ruiz"), "Alejandra Vega Ruiz")
        self.assertEqual(queda("524430000000", "Laura P"), "Laura P")
        self.assertEqual(queda("524430000000", "Laura P", eb_id="9"), "Laura P")       # ya migrado, sin nombre
        self.assertEqual(queda("MAITE LUNA", "Maite"), "MAITE LUNA")                      # más completo en Cecil
        self.assertEqual(queda("MARIA LUNA", "5524000000"), "MARIA LUNA")
        self.assertEqual(queda("ALE", "Alejandra Vega", name_source="manual"), "ALE")
        self.assertEqual(queda("ALE", "Alejandra Vega", eb_id="9"), "Alejandra Vega")    # migrado con el de WhatsApp
        self.assertEqual(queda("Ale V", "Alejandra Vega", eb_id="9"), "Ale V")           # corregido después de migrar
        self.assertEqual(queda("ALE", "Alejandra Vega", etiquetas=[]), "ALE")

    def test_el_dueno_de_la_operacion_se_liga_al_inmueble(self):
        from core.eb_migracion_mapeo import Resolver, mapear_propietario
        r = Resolver(org_id="o", user_id="u", contactos={"7": "c7"}, propiedades={"EB-A": "p1"})
        fila = mapear_propietario({"owner": {"contact_id": 7}, "property": {"public_id": "EB-A"}}, r)
        self.assertEqual((fila["contacto_id"], fila["propiedad_id"], fila["relacion"]), ("c7", "p1", "propietario"))
        self.assertIsNone(mapear_propietario({"owner": None, "property": {"public_id": "EB-A"}}, r))
        self.assertIsNone(mapear_propietario({"owner": {"contact_id": 7}, "property": {"public_id": "EB-Z"}}, r))

    def test_fecha_posterior_no_atrasa(self):
        prev = {"id": "c1", "created_at": "2026-12-20T18:00:00+00:00", "eb_id": "9", "eb_estatus": "Nuevo", "estatus": "nuevo"}
        m = mapear_contacto({"id": 9, "full_name": "X", "status": "Nuevo", "generated_at": "2026-12-20T13:00:00-06:00"})
        self.assertEqual(parche_existente(prev, m, None, "ahora").get("created_at"), None)
        self.assertEqual(parche_existente({**prev, "nombre": "X"}, m, None, "ahora"), {})   # idempotente


if __name__ == "__main__":
    unittest.main()

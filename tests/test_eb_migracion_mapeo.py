"""Tareas, historial, operaciones, intereses, conversaciones y listas: formas
reales del conector de EasyBroker (recortadas) → filas de Cecil."""
from __future__ import annotations

import unittest

from core.eb_migracion_mapeo import (
    Resolver, eb_id_interes, mapear_conversacion, mapear_evento, mapear_interes, mapear_lista,
    mapear_operacion, mapear_tarea, nombres_por_correo,
)


def resolver():
    return Resolver(org_id="o1", user_id="u-yo",
                    contactos={"11930295": "c-eduardo", "22601531": "c-eunice", "20444587": "c-moises", "22214332": "c-susana"},
                    propiedades={"EB-XF7802": "p-torre", "EB-VQ1027": "p-pena", "EB-HW7341": "p-indep"},
                    agentes_email={"juridico@gruponavarro.mx": "u-rodrigo", "marketing@gruponavarro.mx": "u-salva"},
                    agentes_nombre={"nora navarro": "u-nora", "gabriela sanchez": "u-gaby", "yesica cisneros": "u-yesi"})


class Tareas(unittest.TestCase):
    def test_completada_con_contacto(self):
        t = {"id": 22684892, "name": "sino, llamar 3/08*", "category": None, "due": None, "completed": True,
             "created_at": "2022-07-27T13:09:01-05:00", "completed_at": "2023-06-05T15:55:53-06:00",
             "assigned_to": "Yesica Cisneros", "created_by": "Nora Navarro",
             "contacts": [{"id": 11930295, "full_name": "Eduardo Antunez"}], "properties": []}
        f = mapear_tarea(t, resolver())
        self.assertEqual((f["eb_id"], f["titulo"], f["completada"], f["fecha_completada"]),
                         ("22684892", "sino, llamar 3/08*", True, "2023-06-05T15:55:53-06:00"))
        self.assertEqual((f["asignado_a"], f["user_id"], f["contacto_id"], f["_contactos"]),
                         ("u-yesi", "u-nora", "c-eduardo", ["c-eduardo"]))
        self.assertEqual(f["created_at"], "2022-07-27T13:09:01-05:00")

    def test_pendiente_de_inmueble_con_agente_y_ligas_faltantes(self):
        t = {"id": 29344785, "name": "Avisarle a Gaby", "completed": False, "completed_at": None,
             "created_at": "2024-04-23T10:42:23-06:00", "assigned_to": "Gabriela Sánchez", "created_by": "Gabriela Sánchez",
             "contacts": [{"id": 999, "full_name": "No migrado"}],
             "properties": [{"public_id": "EB-HW7341"}, {"public_id": "EB-NOEXISTE"}]}
        f = mapear_tarea(t, resolver())
        self.assertFalse(f["completada"])
        self.assertIsNone(f["fecha_completada"])
        self.assertEqual((f["asignado_a"], f["propiedad_id"], f["contacto_id"]), ("u-gaby", "p-indep", None))
        self.assertIn("No migrado", f["notas"])
        self.assertIn("EB-NOEXISTE", f["notas"])

    def test_un_dia_sin_hora_queda_en_ese_dia_en_mexico(self):
        def entrega(due):
            return mapear_tarea({"id": 1, "name": "x", "due": due, "completed": False}, resolver())["fecha_entrega"]
        self.assertEqual(entrega("2026-12-02"), "2026-12-02T12:00:00-06:00")
        self.assertEqual(entrega("2026-10-12T14:00:00-06:00"), "2026-10-12T14:00:00-06:00")
        self.assertIsNone(entrega(None))

    def test_el_correo_dice_de_que_cuenta_es_el_nombre_de_easybroker(self):
        r = resolver()
        r.agentes_email = {"contacto@x.mx": "u-1", "juridico@x.mx": "u-2"}
        r.agentes_nombre = {"navarro": "u-1", "rodrigo bolanos": "otra-cuenta", **nombres_por_correo([
            {"listing_agent": {"name": "Yesica Cisneros", "email": "Contacto@x.mx"}, "status": "closed"},
            {"assigned_to": {"name": "Rodrigo Bolaños", "email": "juridico@x.mx"}, "created_by": None},
            {"owner": {"name": "Ya no está", "email": "otro@x.mx"}}, None], r.agentes_email)}
        self.assertEqual((r.agente("Yesica Cisneros"), r.agente("Rodrigo Bolaños"), r.agente("Ya no está")), ("u-1", "u-2", None))


class Historial(unittest.TestCase):
    def test_nota_llamada_y_cambio_de_estatus(self):
        r = resolver()
        nota = {"id": 99773147, "event": "activity_created", "happened_at": "2026-12-20T17:33:00-06:00", "by": "Nora Navarro",
                "activity": {"type": "call", "category": "Call", "author": {"name": "Nora Navarro", "team_member": True},
                             "subject": None, "body": "Ocupado"},
                "contacts": [{"id": 22601531}], "properties": []}
        f, _ = mapear_evento(nota, r)
        self.assertEqual((f["eb_id"], f["tipo"], f["texto"], f["user_id"], f["contacto_id"]),
                         ("ev:99773147", "llamada", "Ocupado", "u-nora", "c-eunice"))
        cambio = {"id": 1, "event": "contact_status_changed", "happened_at": "x", "by": "Salvador X", "status": "Contactado",
                  "contacts": [{"id": 22601531}], "properties": []}
        f, _ = mapear_evento(cambio, r)
        self.assertEqual(f["tipo"], "cambio_estatus")
        self.assertIn("Contactado", f["texto"])
        self.assertIn("[Salvador X]", f["texto"])   # autor que no es del equipo de Cecil queda escrito

    def test_web_request_de_lead_y_omitidos(self):
        r = resolver()
        wr = {"id": 2, "event": "activity_created", "happened_at": "x", "by": "EasyBroker",
              "activity": {"type": "web_request", "category": "Web Request", "author": {"name": "Eunice", "team_member": False},
                           "subject": None, "body": "Formulario Meta"},
              "contacts": [{"id": 22601531}], "properties": [{"public_id": "EB-XF7802"}]}
        f, _ = mapear_evento(wr, r)
        self.assertEqual((f["tipo"], f["propiedad_id"], f["user_id"]), ("solicitud", "p-torre", "u-yo"))
        self.assertTrue(f["texto"].startswith("De: Eunice"))
        self.assertEqual(mapear_evento({"id": 3, "event": "contact_description_changed", "contacts": [{"id": 22601531}]}, r),
                         (None, "evento_sin_contenido"))
        self.assertEqual(mapear_evento({"id": 4, "event": "activity_created", "activity": {"type": "note"},
                                        "contacts": [{"id": 1}]}, r), (None, "sin_destino"))
        self.assertEqual(mapear_evento({"id": 5, "event": "activity_created", "activity": {"type": "task"},
                                        "contacts": [{"id": 22601531}]}, r)[1], "tarea")


class Operaciones(unittest.TestCase):
    def test_cierre_con_todas_las_comisiones(self):
        t = {"id": 1183572, "operation_type": "sale", "status": "closed", "property": {"public_id": "EB-VQ1027"},
             "owner": {"contact_id": 20444587, "name": "Moisés"}, "client": {"contact_id": 22214332, "name": "Susana"},
             "listing_agent": {"name": "Rodrigo", "email": "juridico@gruponavarro.mx"},
             "buyer_agent": {"name": "Rodrigo", "email": "juridico@gruponavarro.mx"},
             "asking_price": 1350000.0, "reservation_amount": 295000.0, "reservation_currency": "MXN",
             "closing_price": 1275000.0, "closing_currency": "MXN", "company_commission": 32512.5,
             "listing_agent_commission": 9562.5, "buyer_agent_commission": 21675.0, "total_commission": 63750.0,
             "commission_currency": "MXN", "listed_on": "2026-03-25", "reserved_on": "2026-11-15",
             "closed_on": "2026-12-15", "created_at": "2026-12-14T17:49:00-06:00", "created_by": "Rodrigo"}
        f = mapear_operacion(t, resolver())
        self.assertEqual((f["eb_id"], f["eb_estatus"], f["etapa"], f["tipo_operacion"], f["propiedad_id"]),
                         ("1183572", "closed", "cerrada", "venta", "p-pena"))
        self.assertEqual((f["comision_total"], f["comision_inmobiliaria"], f["opcionador_comision"], f["asesor_comision"]),
                         (63750.0, 32512.5, 9562.5, 21675.0))
        self.assertEqual((f["opcionador_user_id"], f["asesor_user_id"], f["comprador_contacto_id"]),
                         ("u-rodrigo", "u-rodrigo", "c-susana"))
        self.assertEqual((f["fecha_reserva"], f["fecha_cierre"], f["precio_publicacion"], f["cobrado"]),
                         ("2026-11-15", "2026-12-15", 1350000.0, True))

    def test_pendiente_y_sin_inmueble_en_cecil(self):
        t = {"id": 7, "operation_type": "rental", "status": "pending", "property": {"public_id": "EB-FUERA", "title": "Depto"},
             "total_commission": None}
        f = mapear_operacion(t, resolver())
        self.assertEqual((f["etapa"], f["tipo_operacion"], f["propiedad_id"], f["cobrado"]), ("reservada", "renta", None, False))
        self.assertIn("EB-FUERA", f["notas"])


class Intereses(unittest.TestCase):
    I = {"status": "interested", "comments": "Busca $1'200", "created_at": "2026-12-20T18:54:25-06:00",
         "updated_at": "2026-12-20T19:10:22-06:00", "contact": {"id": 22601531},
         "property": {"public_id": "EB-XF7802", "mls": False}}

    def test_con_estatus_y_comentario(self):
        f, _ = mapear_interes(self.I, resolver())
        self.assertEqual((f["eb_id"], f["relacion"], f["eb_estatus"], f["comentario"], f["contacto_id"], f["propiedad_id"]),
                         ("22601531:EB-XF7802", "interes", "interested", "Busca $1'200", "c-eunice", "p-torre"))
        self.assertEqual(eb_id_interes(self.I), "22601531:EB-XF7802")

    def test_mls_y_faltantes(self):
        r = resolver()
        self.assertEqual(mapear_interes({**self.I, "property": {"public_id": "X", "mls": True}}, r), (None, "mls"))
        self.assertEqual(mapear_interes({**self.I, "contact": {"id": 1}}, r), (None, "sin_contacto"))
        self.assertEqual(mapear_interes({**self.I, "property": {"public_id": "EB-NO"}}, r), (None, "sin_propiedad"))


class Conversaciones(unittest.TestCase):
    def test_un_renglon_por_mensaje(self):
        conv = {"id": 17644546, "contact_id": 22601531, "last_message": "último",
                "messages": [{"id": 1, "type": "whatsapp", "body": "Hola", "author": {"name": "Eunice", "team_member": False},
                              "created_at": "2026-12-20T18:54:25-06:00"},
                             {"id": 2, "type": "note", "body": "Le llamo", "author": {"name": "Nora Navarro", "team_member": True}}]}
        filas, motivo = mapear_conversacion(conv, resolver())
        self.assertEqual(motivo, "")
        self.assertEqual([f["eb_id"] for f in filas], ["conv:17644546:1", "conv:17644546:2"])
        self.assertEqual((filas[0]["tipo"], filas[1]["user_id"]), ("whatsapp", "u-nora"))
        self.assertIn("De: Eunice", filas[0]["texto"])

    def test_sin_mensajes_usa_el_ultimo_y_sin_contacto_se_omite(self):
        filas, _ = mapear_conversacion({"id": 9, "contact_id": 22601531, "last_message": "Lead de WhatsApp"}, resolver())
        self.assertEqual((len(filas), filas[0]["eb_id"]), (1, "conv:9:ultimo"))
        self.assertEqual(mapear_conversacion({"id": 9, "contact_id": 1}, resolver()), ([], "sin_contacto"))


class Listas(unittest.TestCase):
    def test_lista_con_inmuebles(self):
        lst = {"id": 405086, "name": "Sra. Cristina", "owner": "Salvador Bolaños Navarro", "share_url": "https://eb/l",
               "properties": [{"public_id": "EB-XF7802"}, {"public_id": "EB-TR7928"}], "contacts": [],
               "updated_at": "2026-01-19T20:08:08-06:00"}
        fila, items = mapear_lista(lst, resolver())
        self.assertEqual((fila["eb_id"], fila["nombre"], fila["share_url"]), ("405086", "Sra. Cristina", "https://eb/l"))
        self.assertEqual(items, [{"eb_public_id": "EB-XF7802", "propiedad_id": "p-torre"},
                                 {"eb_public_id": "EB-TR7928", "propiedad_id": None}])


if __name__ == "__main__":
    unittest.main()

"""A message Meta rejected must never be stored or shown as sent."""
import asyncio
import unittest

from routers import whatsapp_send_errors as se


class CamposDeEnvioTests(unittest.TestCase):
    def setUp(self):
        se.limpiar_error()

    def test_aceptado_por_meta_queda_enviado(self):
        self.assertEqual(se.campos_de_envio("out", "ia", "wamid.1"), {"status": "enviado"})

    def test_sin_id_de_meta_queda_fallido_con_razon(self):
        se.registrar_error({"code": 190, "message": "Error validating access token"})
        campos = se.campos_de_envio("out", "ia", None)
        self.assertEqual(campos["status"], "fallido")
        self.assertIn("vuelve a conectarlo", campos["entrega_error"])
        # The error is consumed: the next failure without detail is generic.
        self.assertEqual(se.campos_de_envio("out", "agente", None)["entrega_error"], se.FALLA_GENERICA)

    def test_ventana_cerrada_pide_plantilla(self):
        se.registrar_error({"code": 131047, "message": "Re-engagement message"})
        self.assertIn("plantilla", se.campos_de_envio("out", "ia", None)["entrega_error"])

    def test_entrantes_y_notas_no_se_tocan(self):
        self.assertEqual(se.campos_de_envio("in", "lead", None), {})
        self.assertEqual(se.campos_de_envio("out", "sistema", None), {})

    def test_error_desconocido_conserva_detalle_de_meta(self):
        texto = se.explicar({"code": 999999, "message": "Something odd"})
        self.assertIn("Something odd", texto)

    def test_errores_no_se_mezclan_entre_conversaciones(self):
        async def envio(code):
            se.registrar_error({"code": code, "message": ""} if code else None)
            await asyncio.sleep(0)
            return se.campos_de_envio("out", "ia", None)["entrega_error"]

        async def main():
            return await asyncio.gather(asyncio.create_task(envio(190)),
                                        asyncio.create_task(envio(131047)))

        a, b = asyncio.run(main())
        self.assertIn("conectarlo", a)
        self.assertIn("plantilla", b)


class AcusesTests(unittest.TestCase):
    def test_entregado_solo_avanza(self):
        filtro, cuerpo = se.cambio_por_acuse({"id": "w1", "status": "delivered"})
        self.assertEqual(cuerpo, {"status": "entregado"})
        self.assertEqual(filtro["wa_message_id"], "eq.w1")
        self.assertNotIn("leido", filtro["or"])

    def test_leido_no_pisa_fallido(self):
        filtro, cuerpo = se.cambio_por_acuse({"id": "w1", "status": "read"})
        self.assertEqual(cuerpo, {"status": "leido"})
        self.assertNotIn("fallido", filtro["or"])

    def test_fallido_guarda_razon_clara(self):
        _, cuerpo = se.cambio_por_acuse({"id": "w1", "status": "failed", "errors": [
            {"code": 131026, "title": "Message undeliverable"}]})
        self.assertEqual(cuerpo["status"], "fallido")
        self.assertIn("no puede recibir", cuerpo["entrega_error"])

    def test_sin_id_se_ignora(self):
        self.assertIsNone(se.cambio_por_acuse({"status": "read"}))


if __name__ == "__main__":
    unittest.main()

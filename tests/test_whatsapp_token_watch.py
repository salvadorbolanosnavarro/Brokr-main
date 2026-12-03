"""The Meta connection of a number must warn before it expires."""
from datetime import datetime, timedelta, timezone
import unittest

from routers.whatsapp_token_watch import accion_para


AHORA = datetime(2026, 12, 3, tzinfo=timezone.utc)


class AccionParaTests(unittest.TestCase):
    def test_vencido_se_marca_una_sola_vez(self):
        n = {"token_expires_at": (AHORA - timedelta(days=1)).isoformat(), "token_valido": True}
        self.assertEqual(accion_para(n, AHORA), "vencido")
        n["token_valido"] = False
        self.assertIsNone(accion_para(n, AHORA))

    def test_avisa_la_semana_antes(self):
        n = {"token_expires_at": (AHORA + timedelta(days=3)).isoformat(), "token_valido": True}
        self.assertEqual(accion_para(n, AHORA), "por_vencer")

    def test_lejos_o_sin_fecha_no_hace_nada(self):
        self.assertIsNone(accion_para({"token_expires_at": (AHORA + timedelta(days=30)).isoformat()}, AHORA))
        self.assertIsNone(accion_para({"token_expires_at": None}, AHORA))


if __name__ == "__main__":
    unittest.main()

"""Permanent guard for /contactos/importar-eb new-contact POST Core routing."""
from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
ROUTER = ROOT / "routers" / "easybroker_contact_import.py"


class MainEbContactCreatePostCoreRefactorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.block = ROUTER.read_text(encoding="utf-8")

    def test_new_contact_post_uses_core_with_exact_legacy_statuses(self):
        block = self.block
        self.assertIn('await _escribir(post_rows, "contactos", fila=nuevo,', block)
        self.assertIn('prefer="return=minimal"', block)
        self.assertIn('timeout=20', block)
        self.assertIn('accepted_statuses=(200, 201)', block)
        self.assertNotIn('ri = await client.post(', block)
        self.assertNotIn('/rest/v1/contactos', block)

    def test_counter_and_dedup_cache_contract_are_preserved(self):
        block = self.block
        # El contador y la caché de duplicados (por eb_id, teléfono y correo)
        # viven ahora en IndiceContactos / guardar_contactos.
        self.assertIn('conteo["importados"] += 1', block)
        self.assertIn('indice.agregar(nuevo)', block)
        self.assertIn('self.por_tel.setdefault(clave_telefono(c["telefono"]), c)', block)
        self.assertIn('self.por_mail.setdefault(c["email"].strip().lower(), c)', block)
        self.assertIn('except httpx.HTTPStatusError:\n                conteo["errores"] += 1', block)


if __name__ == "__main__":
    unittest.main()

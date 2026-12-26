"""Permanent guard for /contactos/importar-eb existing-contact PATCH Core routing."""
from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
ROUTER = ROOT / "routers" / "easybroker_contact_import.py"
MAPEO = ROOT / "core" / "eb_contactos.py"


class MainEbContactExistingPatchCoreRefactorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.block = ROUTER.read_text(encoding="utf-8")
        cls.mapeo = MAPEO.read_text(encoding="utf-8")

    def test_existing_contact_patch_uses_core_with_exact_legacy_statuses(self):
        block = self.block
        self.assertIn('patch["updated_at"] = ahora', self.mapeo)
        self.assertIn('filtro_patch = {"org_id": f"eq.{org_id}"} if org_id else {"user_id": f"eq.{user_id}"}', block)
        self.assertIn('await _escribir(patch_rows, "contactos", {"id": f"eq.{existente[\'id\']}", **filtro_patch},', block)
        self.assertIn('fila=patch,', block)
        self.assertIn('timeout=20', block)
        self.assertIn('accepted_statuses=(200, 204)', block)
        self.assertNotIn('rb = await client.patch(', block)
        self.assertNotIn('/rest/v1/contactos?id=eq.', block)

    def test_fill_only_and_counter_contract_are_preserved(self):
        block = self.block
        self.assertIn('if not existente.get(campo) and m.get(campo):', self.mapeo)
        self.assertIn('if not patch:\n                conteo["omitidos"] += 1', block)
        self.assertIn('conteo["actualizados"] += 1', block)
        self.assertIn('except httpx.HTTPStatusError:\n                conteo["errores"] += 1', block)


if __name__ == "__main__":
    unittest.main()

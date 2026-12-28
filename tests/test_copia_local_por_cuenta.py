"""La copia local de Contactos/Clientes es por cuenta y se borra al cerrar sesión."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CopiaLocalPorCuentaTests(unittest.TestCase):
    def test_llave_por_cuenta_y_sin_la_copia_compartida_vieja(self):
        # La copia vive en IndexedDB (lista-por-partes.js), con el id de la cuenta como llave.
        js = (ROOT / "lista-por-partes.js").read_text(encoding="utf-8")
        self.assertIn("PREFIJO = 'brokr_contactos_cache:'", js)
        self.assertIn("localStorage.getItem(PREFIJO + uid) === 'idb'", js)
        self.assertIn("if (!vale || String(c.key).split('|')[0] !== uid) c.delete();", js)
        self.assertIn("s.put(filas, uid + cfg.llave)", js)
        self.assertIn("['brokr_contactos_cache', 'brokr_clientes_cache',", js)
        for pagina in ("contactos.html", "clientes.html"):
            html = (ROOT / pagina).read_text(encoding="utf-8")
            self.assertNotIn("localStorage.setItem(LS_CACHE", html, pagina)

    def test_cerrar_sesion_y_borrar_cuenta_limpian_las_copias(self):
        js = (ROOT / "app-shell.js").read_text(encoding="utf-8")
        self.assertIn("function limpiarCopiasLocales()", js)
        self.assertIn("indexedDB.deleteDatabase('bk-listas')", js)
        self.assertEqual(len(re.findall(r"limpiarCopiasLocales\(\);", js)), 2)


class ReglasRapidasContactosTests(unittest.TestCase):
    def test_script_y_reversa(self):
        sql = (ROOT / "sql-manual" / "20261010-contactos-reglas-rapidas.sql").read_text(encoding="utf-8")
        self.assertNotIn("using (fila_de_mi_organizacion(", sql)
        self.assertNotIn("using (contacto_en_mis_tareas(", sql)
        self.assertIn("(select auth.uid())", sql)
        self.assertIn("(select public.mi_org())", sql)
        self.assertIn("respaldo_contactos_20261010.politicas", sql)
        rev = (ROOT / "sql-manual" / "20261010-contactos-reglas-rapidas-REVERSA.sql").read_text(encoding="utf-8")
        self.assertIn("drop function if exists public.contactos_de_mis_tareas()", rev)


if __name__ == "__main__":
    unittest.main()

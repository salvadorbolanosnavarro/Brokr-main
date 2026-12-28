"""Con miles de contactos la lista se dibuja por partes y «Más filtros» abre al instante."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.build_cecil_canary import MODULOS_PRODUCCION, PAGINAS_EN_PARALELO, git, DESIGN_REF, with_production_modules

ROOT = Path(__file__).resolve().parents[1]


class ListaPorPartes(unittest.TestCase):
    def revisar(self, leer):
        contactos, clientes, plus = leer('contactos.html'), leer('clientes.html'), leer('crm-plus.js')
        for pagina in (contactos, clientes):
            self.assertIn('<script src="lista-por-partes.js"></script>', pagina)
        self.assertIn('bkPintarPorPartes(lista, filtrados,', contactos)
        self.assertNotIn('lista.innerHTML = filtrados.map', contactos)
        self.assertIn("bkPintarPorPartes(col.querySelector('.kb-col__body'), cards, kbCard)", clientes)
        # La ventana no espera a la red; sólo «Aplicar» lo hace, y si hace falta.
        abrir = re.search(r'window\.crmAbrirFiltros = .*?document\.body\.appendChild\(ov\)', plus, re.S).group(0)
        self.assertNotIn('await cargarExtrasFiltros', abrir.split("[data-ok]")[0])
        self.assertIn('await cargarExtrasFiltros()', plus)

        # Nadie vuelve a guardar miles de contactos en localStorage ni a bajarlos en fila.
        for texto in (contactos, clientes, leer('contactos-ficha.js')):
            self.assertNotIn('LS_CACHE', texto)
            self.assertIn('bkContactos.guardar(_contactosMem)', texto)
        for pagina in (contactos, clientes):
            self.assertIn('await bkContactos.traer(', pagina)
            self.assertIn('bkContactos.aviso(', pagina)
        inmuebles = leer('propiedades.html')
        self.assertLess(inmuebles.index('<script src="lista-por-partes.js"></script>'), inmuebles.index('bkInmuebles.leer()'))
        self.assertIn('await bkInmuebles.traer(', inmuebles)
        self.assertNotIn('await cargarPermisoEliminar()', inmuebles)
        self.assertIn('bkInmuebles.esperar(() => openPropForm(id))', inmuebles)
        for pagina in (contactos, clientes):
            self.assertIn('bkContactos.esperar(() => abrirModal(id))', pagina)
        self.assertIn("indexedDB.deleteDatabase('bk-listas')", leer('app-shell.js'))

    @unittest.skipUnless(shutil.which('node'), 'node')
    def test_carga(self):
        with tempfile.NamedTemporaryFile('w', suffix='.js') as f:
            f.write(PAGINAS_EN_PARALELO); f.flush()
            r = subprocess.run(['node', str(ROOT / 'tests/check_carga_contactos.cjs'), f.name], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_broquer(self):
        self.revisar(lambda n: (ROOT / n).read_text(encoding='utf-8'))

    def test_cecil(self):
        self.assertIn('lista-por-partes.js', MODULOS_PRODUCCION)
        self.revisar(lambda n: with_production_modules(n, git('show', DESIGN_REF + ':' + n).decode()))


if __name__ == '__main__':
    unittest.main()

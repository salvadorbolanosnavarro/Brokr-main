"""Con miles de contactos la lista se dibuja por partes y «Más filtros» abre al instante."""
import re
import unittest
from pathlib import Path

from scripts.build_cecil_canary import MODULOS_PRODUCCION, git, DESIGN_REF, with_production_modules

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

    def test_broquer(self):
        self.revisar(lambda n: (ROOT / n).read_text(encoding='utf-8'))

    def test_cecil(self):
        self.assertIn('lista-por-partes.js', MODULOS_PRODUCCION)
        self.revisar(lambda n: with_production_modules(n, git('show', DESIGN_REF + ':' + n).decode()))


if __name__ == '__main__':
    unittest.main()

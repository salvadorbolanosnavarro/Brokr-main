"""Rapidez y buscador de Cecil: copia local corta, buscador y lo que se borra al salir."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import cecil_experiencia  # noqa: E402


class ExperienciaCecilTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'sin node')
    def test_copia_local_y_buscador(self):
        r = subprocess.run(['node', str(ROOT / 'tests/check_experiencia.cjs')], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_lo_recordado_se_borra_al_salir(self):
        origen = (ROOT / 'scripts/cecil_experiencia.py').read_text(encoding='utf-8')
        self.assertIn("k.startsWith('bk_arranque') || k.startsWith('bk_busca')", origen)
        self.assertIn("LLAVE = 'bk_busca:' + cfg.uid", (ROOT / 'buscador-global.js').read_text(encoding='utf-8'))
        self.assertIn("ARRANQUE = 'bk_arranque:'", cecil_experiencia.MEMORIA)

    def test_si_el_diseno_cambia_no_se_publica_a_medias(self):
        with self.assertRaises(ValueError):
            cecil_experiencia.apply('app-shell.js', 'otra cosa')
        self.assertEqual(cecil_experiencia.apply('isr.html', 'igual'), 'igual')


    def test_la_foto_ligera_usa_el_mismo_nombre_en_web_y_servidor(self):
        from core.fotos_ligeras import NOMBRE, ruta_ligera
        js = (ROOT / 'fotos-ligeras.js').read_text(encoding='utf-8')
        self.assertIn(NOMBRE.pattern, js)
        self.assertEqual(ruta_ligera('prop_1.jpg'), 'mini/prop_1.jpg.webp')
        self.assertIn("m[1] + 'mini/' + m[2] + '.webp'", js)

    def test_el_contacto_de_la_tarea_se_escapa_en_el_calendario(self):
        js = cecil_experiencia.apply('tareas-calendario.js', (ROOT / 'tareas-calendario.js').read_text(encoding='utf-8'))
        self.assertIn('tk-persona">\' + esc(persona)', js)
        self.assertIn("esc(t.titulo + quien)", js)

    @unittest.skipUnless(shutil.which('node'), 'sin node')
    def test_buscar_por_palabras_y_ventanas_en_iphone(self):
        r = subprocess.run(['node', str(ROOT / 'tests/check_cecil_base.cjs')], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_un_cambio_en_las_fotos_o_la_agenda_no_pasa_en_silencio(self):
        for archivo in ('propiedades-ficha.js', 'tareas.html', 'home-design.js', 'landing.html', 'index.html'):
            with self.assertRaises(ValueError, msg=archivo):
                cecil_experiencia.apply(archivo, 'otra cosa')


if __name__ == '__main__':
    unittest.main()

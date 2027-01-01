"""Cecil's approved screens: what each one decides and how they are installed."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import cecil_pantallas  # noqa: E402


class PantallasTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_priorities_appointments_and_directory(self):
        subprocess.run(['node', str(Path(__file__).with_name('check_cecil_pantallas.cjs'))], check=True, env={'TZ': 'America/Mexico_City', 'PATH': __import__('os').environ['PATH']})

    def test_a_changed_design_stops_the_build(self):
        for name in cecil_pantallas.PAGINAS:
            with self.assertRaises(ValueError):
                cecil_pantallas.apply(name, '<html></html>')

    def test_styles_come_before_the_shared_layers(self):
        css = (ROOT/'scripts/cecil_pantallas.css').read_text(encoding='utf-8')
        self.assertIn('@layer cecil-pantallas', css)
        self.assertEqual(css.count('{'), css.count('}'))
        page = cecil_pantallas.apply('otra.html', '<head></head><script src="app-shell.js" defer></script>')
        self.assertIn('cecil-pantallas.css', page)


if __name__ == '__main__':
    unittest.main()

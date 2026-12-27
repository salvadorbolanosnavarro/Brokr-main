"""Tareas carga todas las pendientes, no sólo las 500 más viejas (Broquer y Cecil)."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from scripts.build_cecil_canary import DESIGN_REF, git, with_production_modules

ROOT = Path(__file__).resolve().parents[1]
PRUEBA = """
const pedidas = [];
const sbFetch = async ruta => {
  const q = new URLSearchParams(ruta.split('?')[1]); pedidas.push(ruta);
  const n = q.get('completada') === 'eq.false' ? N : 3000, o = +(q.get('offset') || 0);
  return Array.from({ length: Math.max(0, Math.min(+q.get('limit'), 1000, n - o)) }, (_, i) => ({ id: q.get('completada') + (o + i) }));
};
traerTareas().then(t => console.log(JSON.stringify([t.length, new Set(t.map(x => x.id)).size])));
"""


class TareasTodas(unittest.TestCase):
    def revisar(self, html):
        self.assertIn("      traerTareas(),\n", html)
        self.assertNotIn("nullslast,created_at.desc&limit=500'", html.replace("fecha_completada.desc.nullslast,created_at.desc&limit=500'", ""))
        funcion = re.search(r"async function traerTareas\(\) \{.*?\n\}\n", html, re.S).group(0)
        for n in (0, 999, 1000, 1514, 2000):
            r = subprocess.run(["node", "-e", f"const N = {n};" + funcion + PRUEBA], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout), [n + 500, n + 500])

    @unittest.skipUnless(shutil.which("node"), "node")
    def test_broquer(self):
        self.revisar((ROOT / "tareas.html").read_text(encoding="utf-8"))

    @unittest.skipUnless(shutil.which("node"), "node")
    def test_cecil(self):
        self.revisar(with_production_modules("tareas.html", git("show", DESIGN_REF + ":tareas.html").decode()))


if __name__ == "__main__":
    unittest.main()

"""Grupo Navarro: las fotos descargadas o enviadas a Facebook llevan logotipo.

Lo decide la empresa de la cuenta (/org), no el correo. Las que van a fichas,
inmuebles (y por ellos al sitio) y video salen limpias, porque los agentes
externos no comparten fotos con logotipo ajeno. Se ejecuta de verdad el código de image-cleaner.html con Node.
"""
import re
import shutil
import subprocess
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

ENTORNO = """
const guardado = {sb_user: JSON.stringify({email: EMAIL}), sb_token: 't'};
globalThis.localStorage = {getItem: k => guardado[k] || null};
globalThis.sessionStorage = {getItem: () => null, setItem: () => {}};
globalThis.window = {addEventListener: () => {}};
globalThis.API_BASE = 'https://api';
globalThis.fetch = async () => ORG === null
  ? {ok: false, status: 500} : {ok: true, status: 200, json: async () => ({org_id: ORG})};
"""
PRUEBA = """
const avisos = [];
showToast = m => avisos.push(m);
results = [{content_type: 'image/jpeg', cleaned_b64: 'AAA'}, null];
files = [{name: 'a.heic'}, {name: 'b.jpg'}];
addWatermark = async u => { if (FALLA) throw new Error('logo'); return u + '#logo'; };
editadasConMarca().then(r => console.log(JSON.stringify({fotos: r && r.map(x => x.url.endsWith('#logo')), avisos: avisos.length})));
"""
NAVARRO = "'41bc8e00-0a77-438b-9fc9-36089d7d8490'"


@unittest.skipUnless(NODE, "node no está disponible en este entorno")
class MarcaDeAguaTests(unittest.TestCase):
    def correr(self, email, org, falla="false"):
        html = (ROOT / "image-cleaner.html").read_text(encoding="utf-8")
        script = re.search(r"<script>([\s\S]*?)</script>", html).group(1)
        marca = script[script.index("const WATERMARK_LOGO_SRC"):script.index("// ── Drag & drop")]
        juntar = script[script.index("function collectEditedImages"):script.index("async function useInFacebookAds")]
        codigo = (f"const EMAIL={email!r}, ORG={org}, FALLA={falla};\nlet results, files, showToast;\n"
                  + ENTORNO + marca + juntar + PRUEBA)
        p = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def test_equipo_lleva_logo_con_cualquier_correo(self):
        self.assertEqual(self.correr("nuevo@otro.com", NAVARRO), '{"fotos":[true],"avisos":0}')

    def test_otra_inmobiliaria_nunca_lleva_logo(self):
        self.assertEqual(self.correr("x@otra.com", "'otra-org'"), '{"fotos":[false],"avisos":0}')

    def test_sin_conexion_decide_el_correo(self):
        self.assertEqual(self.correr("contacto@gruponavarro.mx", "null"), '{"fotos":[true],"avisos":0}')
        self.assertEqual(self.correr("x@otra.com", "null"), '{"fotos":[false],"avisos":0}')

    def test_si_falla_el_logo_no_sale_sin_marca(self):
        self.assertEqual(self.correr("a@b.c", NAVARRO, "true"), '{"fotos":null,"avisos":1}')

    def test_descargas_con_logo_e_inventario_limpio(self):
        html = (ROOT / "image-cleaner.html").read_text(encoding="utf-8")

        def funcion(nombre):
            return re.search(r"function " + nombre + r"\(.*?\n}\n", html, re.S).group(0)

        for con in ("downloadOne", "buildResultFile"):
            self.assertIn("await imagenFinal(res)", funcion(con))
        self.assertIn("editadasConMarca()", funcion("useInFacebookAds"))
        for sin in ("useInFicha", "useInNuevoInmueble", "useInVideo"):
            self.assertIn("= collectEditedImages()", funcion(sin))
            self.assertNotIn("Marca", funcion(sin))
        self.assertNotIn("imagenFinal", funcion("collectEditedImages"))


if __name__ == "__main__":
    unittest.main()

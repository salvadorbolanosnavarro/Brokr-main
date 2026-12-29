"""La app de iOS es Cecil (CECIL_LANZAMIENTO.md, "App de iOS: Broquer → Cecil").

Misma app y mismo bundle com.broquer.app (quien ya la tiene recibe Cecil como
actualización), nombre y scheme "Cecil", ícono de la aleta, y ios-app/sync-web.sh
empaqueta la construcción de Cecil (scripts/build_cecil_canary.py), no la raíz.
"""
import importlib.util
import json
import os
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IOS = ROOT / "ios-app"
APP = IOS / "ios" / "App" / "App"
# El constructor de Cecil se niega a correr sobre main+staging (sync-main-a-staging.yml);
# ahí esta prueba corre aparte, sobre el árbol limpio de la fuente.
COMBINED_STAGING_TREE = os.getenv("CECIL_BUILD_TREE") == "staging-combined"


class IOSCecilIdentityTests(unittest.TestCase):
    def test_capacitor_config_is_cecil_with_same_bundle(self):
        cfg = json.loads((IOS / "capacitor.config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["appId"], "com.broquer.app")
        self.assertEqual(cfg["appName"], "Cecil")
        self.assertEqual(cfg["ios"]["scheme"], "Cecil")
        self.assertEqual(cfg["webDir"], "www")
        # "automatic" made pages as tall as the screen jump forever, and "always" let
        # headers and open windows slide under the camera. With "never" the web page
        # fills the screen and leaves the room itself (env(safe-area-inset-top)).
        self.assertEqual(cfg["ios"]["contentInset"], "never")
        self.assertLessEqual(cfg["plugins"]["SplashScreen"]["launchShowDuration"], 300)

    def test_the_page_leaves_room_for_the_camera(self):
        css = (IOS.parent / "scripts" / "cecil_mobile_fields.css").read_text(encoding="utf-8")
        self.assertIn("--arriba: env(safe-area-inset-top, 0px)", css)
        for ventana in (".bk-design-header", ".bk-profile-drawer", ".bk-ficha-ov", ".prop-modal-overlay", ".overlay", ".lightbox-close"):
            self.assertIn(ventana, css)

    def test_xcode_bundle_unchanged(self):
        pbx = (IOS / "ios" / "App" / "App.xcodeproj" / "project.pbxproj").read_text(encoding="utf-8")
        self.assertEqual(pbx.count("PRODUCT_BUNDLE_IDENTIFIER = com.broquer.app;"), 2)

    def test_visible_name_is_cecil(self):
        with open(APP / "Info.plist", "rb") as f:
            info = plistlib.load(f)
        self.assertEqual(info["CFBundleDisplayName"], "Cecil")
        for key, value in info.items():
            if key.endswith("UsageDescription"):
                self.assertNotRegex(value, r"Broquer|Brokr|\bBroq\b", key)
        strings = (APP / "es.lproj" / "InfoPlist.strings").read_text(encoding="utf-8")
        self.assertIn('"CFBundleDisplayName" = "Cecil";', strings)


class IOSCecilIconTests(unittest.TestCase):
    def setUp(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow no está instalado")
        self.Image = Image
        spec = importlib.util.spec_from_file_location("gen_master_assets", IOS / "gen-master-assets.py")
        self.gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.gen)

    def centro_aleta(self, im, fondo):
        from PIL import ImageChops
        diff = self.Image.new("RGB", im.size, fondo)
        x0, y0, x1, y1 = ImageChops.difference(im.convert("RGB"), diff).convert("L").point(lambda v: 255 if v > 60 else 0).getbbox()
        return (x0 + x1) / 2, (y0 + y1) / 2

    def test_icon_and_splash_are_the_fin(self):
        self.assertEqual(self.gen.FUENTE, IOS / "cecil-icon.png")
        with tempfile.TemporaryDirectory() as tmp:
            self.gen.main(tmp)
            icon = self.Image.open(Path(tmp) / "icon.png")
            self.assertEqual((icon.size, icon.mode), ((1024, 1024), "RGB"))  # sin alpha (ITMS-90717)
            self.assertEqual(icon.getpixel((4, 4)), (0xFC, 0x57, 0x01))
            colors = {c for _, c in icon.getcolors(1 << 20)}
            self.assertIn((255, 255, 255), colors, "la aleta blanca")
            cx, cy = self.centro_aleta(icon, (0xFC, 0x57, 0x01))
            self.assertLessEqual(max(abs(cx - 512), abs(cy - 512)), 2, "la aleta centrada")
            splash = self.Image.open(Path(tmp) / "splash.png")
            self.assertEqual((splash.size, splash.mode), ((2732, 2732), "RGB"))
            self.assertEqual(splash.getpixel((4, 4)), (255, 255, 255))
            self.assertIn((0xFC, 0x57, 0x01), {c for _, c in splash.getcolors(1 << 22)})
            cx, cy = self.centro_aleta(splash, (255, 255, 255))
            self.assertLessEqual(max(abs(cx - 1366), abs(cy - 1366)), 3)

    def test_versioned_icons_are_up_to_date(self):
        """cecil_api/marca y zapier/cecil/logo.png salen de la misma fuente (--marca)."""
        from PIL import ImageChops
        with tempfile.TemporaryDirectory() as tmp:
            self.gen.marca(Path(tmp), Path(tmp) / "logo.png")
            pares = [(Path(tmp) / n, ROOT / "cecil_api" / "marca" / n)
                     for n in ("icon.png", "touch-icon.png", "monograma.png")]
            pares.append((Path(tmp) / "logo.png", ROOT / "zapier" / "cecil" / "logo.png"))
            for nuevo, versionado in pares:
                a, b = self.Image.open(nuevo), self.Image.open(versionado)
                self.assertEqual((a.size, a.mode), (b.size, b.mode), versionado)
                d = ImageChops.difference(a, b).getextrema()
                peor = max(x[1] for x in d) if isinstance(d[0], tuple) else d[1]
                self.assertLessEqual(peor, 3, f"{versionado} desactualizado: corre ios-app/gen-master-assets.py --marca")
            for n in ("icon.svg", "monograma.svg"):
                self.assertIn("data:image/png;base64,", (ROOT / "cecil_api" / "marca" / n).read_text(encoding="utf-8"))
        self.assertEqual(self.Image.open(ROOT / "cecil_api" / "marca" / "favicon.ico").format, "ICO")


class IOSCecilPackagingTests(unittest.TestCase):
    @unittest.skipIf(COMBINED_STAGING_TREE, "el constructor de Cecil corre sobre main, no sobre main+staging")
    def test_sync_web_packages_the_cecil_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            www = Path(tmp) / "www"
            subprocess.run(["bash", str(IOS / "sync-web.sh"), str(www)], cwd=ROOT, check=True,
                           stdout=subprocess.DEVNULL)
            index = (www / "index.html").read_text(encoding="utf-8")
            self.assertIn("<script data-cecil-llegada>", index)
            self.assertTrue((www / "release.json").is_file())
            # Absolute /cecil/... asset paths of the build resolve inside the app.
            for path in ("cecil/brand", "cecil/ui", "cecil/fonts", "cecil/mobile-fields.css"):
                self.assertTrue((www / path).exists(), path)
            # cecilapp.co lleva la aleta de ios-app/cecil-icon.png (pestaña, logo y apple-touch).
            marca = ROOT / "cecil_api" / "marca"
            for nombre, fuente in (("cecil-icon.png", "touch-icon.png"), ("cecil-monogram.png", "monograma.png"),
                                   ("cecil-monogram.svg", "monograma.svg")):
                self.assertEqual((www / "cecil" / "brand" / nombre).read_bytes(), (marca / fuente).read_bytes(), nombre)
            # Production's pilot controller, as cecilapp.co serves it.
            for name in ("cecil-rollout.js", "cecil-error-probe.js"):
                self.assertEqual((www / "ui" / name).read_bytes(), (ROOT / "ui" / name).read_bytes())
            # Nothing from the backend.
            self.assertFalse(list(www.rglob("*.py")))


if __name__ == "__main__":
    unittest.main()

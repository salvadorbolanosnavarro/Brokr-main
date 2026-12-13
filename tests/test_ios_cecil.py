"""La app de iOS es Cecil (CECIL_LANZAMIENTO.md, "App de iOS: Broquer → Cecil").

Misma app y mismo bundle com.broquer.app (quien ya la tiene recibe Cecil como
actualización), nombre y scheme "Cecil", ícono de la aleta, y ios-app/sync-web.sh
empaqueta la construcción de Cecil (scripts/build_cecil_canary.py), no la raíz.
"""
import importlib.util
import json
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IOS = ROOT / "ios-app"
APP = IOS / "ios" / "App" / "App"


class IOSCecilIdentityTests(unittest.TestCase):
    def test_capacitor_config_is_cecil_with_same_bundle(self):
        cfg = json.loads((IOS / "capacitor.config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["appId"], "com.broquer.app")
        self.assertEqual(cfg["appName"], "Cecil")
        self.assertEqual(cfg["ios"]["scheme"], "Cecil")
        self.assertEqual(cfg["webDir"], "www")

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
    def test_icon_and_splash_are_the_fin(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow no está instalado")
        spec = importlib.util.spec_from_file_location("gen_master_assets", IOS / "gen-master-assets.py")
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        self.assertEqual(gen.FUENTE, ROOT / "cecil_api" / "marca" / "icon.svg")
        with tempfile.TemporaryDirectory() as tmp:
            gen.main(tmp)
            icon = Image.open(Path(tmp) / "icon.png")
            self.assertEqual((icon.size, icon.mode), ((1024, 1024), "RGB"))  # sin alpha (ITMS-90717)
            self.assertEqual(icon.getpixel((4, 4)), (0xFC, 0x57, 0x01))
            colors = {c for _, c in icon.getcolors(1 << 20)}
            self.assertIn((255, 255, 255), colors, "la aleta blanca")
            splash = Image.open(Path(tmp) / "splash.png")
            self.assertEqual((splash.size, splash.mode), ((2732, 2732), "RGB"))
            self.assertEqual(splash.getpixel((4, 4)), (255, 255, 255))
            self.assertIn((0xFC, 0x57, 0x01), {c for _, c in splash.getcolors(1 << 22)})


class IOSCecilPackagingTests(unittest.TestCase):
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
            # Production's pilot controller, as cecilapp.co serves it.
            for name in ("cecil-rollout.js", "cecil-error-probe.js"):
                self.assertEqual((www / "ui" / name).read_bytes(), (ROOT / "ui" / name).read_bytes())
            # Nothing from the backend.
            self.assertFalse(list(www.rglob("*.py")))


if __name__ == "__main__":
    unittest.main()

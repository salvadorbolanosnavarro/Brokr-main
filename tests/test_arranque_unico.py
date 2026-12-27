"""Las tareas de fondo arrancan una sola vez (antes había dos copias de cada una)."""
import asyncio
import re
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from fastapi import APIRouter, FastAPI

from core.arranque import arranque_unico

ROOT = Path(__file__).resolve().parents[1]


async def _vida(app):
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)


class ArranqueUnicoTests(unittest.TestCase):
    def test_cada_funcion_corre_una_vez(self):
        veces = Counter()
        interno, router, app = APIRouter(), APIRouter(), FastAPI()

        @interno.on_event("startup")
        async def profunda():
            veces["profunda"] += 1

        @router.on_event("startup")
        def normal():
            veces["normal"] += 1

        @router.on_event("shutdown")
        async def cierre():
            veces["cierre"] += 1

        router.include_router(interno)
        app.include_router(router)
        arranque_unico(app)
        asyncio.run(_vida(app))
        self.assertEqual(veces, {"profunda": 1, "normal": 1, "cierre": 1})

    def test_app_real_enciende_todas_una_vez(self):
        import main
        veces = Counter()

        def espia(f):
            nombre = f"{f.__module__}.{f.__name__}"

            async def falsa():
                veces[nombre] += 1
            return falsa

        # Ninguna función real corre: se cambia cada una por un contador, también
        # en los routers, por si alguien vuelve a encadenar su arranque propio.
        dobles = {f: espia(f) for f in main.app.router.on_startup}
        routers = {id(r): r for r in self._routers(main.app)}.values()
        parches = [mock.patch.object(r, "on_startup", [dobles.get(f, f) for f in r.on_startup])
                   for r in [main.app.router, *routers]]
        for p in parches:
            p.start()
            self.addCleanup(p.stop)
        asyncio.run(_vida(main.app))
        self.assertGreaterEqual(len(veces), 11)
        self.assertEqual({n: v for n, v in veces.items() if v != 1}, {})
        for ciclo in ("routers.reminders._iniciar_recordatorios", "routers.alertas._iniciar_alertas",
                      "whatsapp._iniciar_seguimientos", "routers.buzon_easybroker._iniciar_revision"):
            self.assertIn(ciclo, veces)

    @staticmethod
    def _routers(app):
        import sys
        for modulo in list(sys.modules.values()):
            r = getattr(modulo, "router", None)
            if isinstance(r, APIRouter) and r.on_startup:
                yield r

    def test_va_despues_del_ultimo_router(self):
        fuente = (ROOT / "main.py").read_text(encoding="utf-8")
        ultimo = [m.start() for m in re.finditer(r"^app\.include_router\(", fuente, re.M)][-1]
        self.assertGreater(fuente.index("\narranque_unico(app)"), ultimo)


if __name__ == "__main__":
    unittest.main()

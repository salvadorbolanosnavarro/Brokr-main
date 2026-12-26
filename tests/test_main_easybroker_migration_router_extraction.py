from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "main.py"
ROUTER = ROOT / "routers" / "easybroker_migration.py"
STATS_ROUTER = ROOT / "routers" / "easybroker_import_stats.py"


class EasyBrokerMigrationRouterExtractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = MAIN.read_text(encoding="utf-8")
        cls.router = ROUTER.read_text(encoding="utf-8")
        cls.stats_router = STATS_ROUTER.read_text(encoding="utf-8")

    def test_routes_live_only_in_routers(self):
        self.assertIn('@router.post("/easybroker/migracion/iniciar")', self.router)
        self.assertIn('@router.get("/easybroker/migracion/estado")', self.router)
        self.assertNotIn('@app.post("/easybroker/migracion/iniciar")', self.main)
        self.assertNotIn('@app.get("/easybroker/migracion/estado")', self.main)
        self.assertIn('app.include_router(easybroker_migration_router)', self.main)
        self.assertIn('@router.post("/easybroker/import-stats")', self.stats_router)
        self.assertNotIn('@app.post("/easybroker/import-stats")', self.main)
        self.assertIn('app.include_router(easybroker_import_stats_router)', self.main)

    def test_coordinator_contract_is_preserved(self):
        # La migración ya no se coordina llamando por HTTP a los endpoints
        # propios con el token del usuario (moría con un redeploy o al vencer
        # el token): es un trabajo persistente por paso y página.
        r = self.router
        self.assertNotIn("127.0.0.1", r)
        self.assertNotIn("_job_migracion_eb", r)
        self.assertIn("await Estado(db, org_id, DUENO_PROCESO).crear_o_reanudar(user_id, reiniciar_pasos=repetir)", r)
        self.assertIn("lanzar(org_id, user_id)", r)
        self.assertIn('@router.on_event("startup")', r)
        self.assertIn("reanudar_pendientes()", r)

    def test_shared_state_and_auth_contract_are_preserved(self):
        r = self.router
        self.assertIn('from core.easybroker_migration import MIGRACIONES, PROGRESO_IMPORT, migration_key', r)
        self.assertIn('await get_user_id_from_token(request)', r)
        self.assertIn('await get_org_id_for_user(user_id)', r)
        self.assertIn('detalle": PROGRESO_IMPORT.get(user_id)', r)
        self.assertIn('Tu sesión expiró. Vuelve a iniciar sesión.', r)

    def test_files_compile(self):
        compile(self.main, "main.py", "exec")
        compile(self.router, "routers/easybroker_migration.py", "exec")
        compile(self.stats_router, "routers/easybroker_import_stats.py", "exec")


if __name__ == "__main__":
    unittest.main()

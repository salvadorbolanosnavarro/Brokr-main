"""«subir --solo-arranque» sube el arranque y nada más.

Sin el filtro subía TODOS los registros del almacén: los 13,158 contactos de
la primera corrida (10,855 de ellos «Descartado») en vez de los 190 que se
pidieron, y los totales de control completos, que dejan el reporte 1 a 1
declarando que falta el 99%.
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from core.eb_extractor import Almacen  # noqa: E402
from extraer_easybroker import lo_del_arranque, registros_a_subir  # noqa: E402


class SubirArranqueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.al = Almacen(Path(self.tmp.name) / "a.sqlite")
        self.al.guardar("contacto", [
            ("1", {"id": 1, "status": "Activo", "_arranque": True, "_detalle": True}),
            ("2", {"id": 2, "status": "Nuevo", "_arranque": True, "_detalle": True}),
            ("3", {"id": 3, "status": "Descartado"}),      # de la corrida vieja
            ("4", {"id": 4, "status": "Basura"}),
        ])
        self.al.guardar("evento", [("9", {"id": 9})])
        self.al.guardar("tarea", [("7", {"id": 7})])
        self.al.manifiesto("contacto", "arranque", 2)
        self.al.manifiesto("contacto", "total", 15944)
        self.al.manifiesto("tarea", "total", 86760)
        self.al.manifiesto("evento", "total", 196410)

    def tearDown(self):
        self.al.cerrar()
        self.tmp.cleanup()

    def test_solo_los_contactos_del_arranque(self):
        ids = [i for i, _p in registros_a_subir(self.al, "contacto", True)]
        self.assertEqual(ids, ["1", "2"], "subió contactos que no son del arranque")

    def test_sin_el_filtro_suben_todos(self):
        ids = [i for i, _p in registros_a_subir(self.al, "contacto", False)]
        self.assertEqual(ids, ["1", "2", "3", "4"])

    def test_los_eventos_van_completos(self):
        self.assertEqual(len(registros_a_subir(self.al, "evento", True)), 1)

    def test_no_sube_entidades_que_no_se_extrajeron(self):
        entidades, _man = lo_del_arranque(self.al)
        self.assertEqual(entidades, ("contacto", "evento"))
        self.assertNotIn("tarea", entidades, "tarea tiene 1 registro suelto, no el barrido")

    def test_manifiesto_acotado_a_lo_extraido(self):
        _ents, man = lo_del_arranque(self.al)
        self.assertEqual(man, {("contacto", "total"): 2})
        self.assertNotIn(("tarea", "total"), man, "86,760 tareas envenenarían el reporte")
        self.assertNotIn(("evento", "total"), man)

    def test_sin_arranque_no_inventa_manifiesto(self):
        """Almacén sin arranque corrido: mejor nada que un total falso."""
        with tempfile.TemporaryDirectory() as d:
            al = Almacen(Path(d) / "b.sqlite")
            try:
                self.assertEqual(lo_del_arranque(al)[1], {})
            finally:
                al.cerrar()


if __name__ == "__main__":
    unittest.main()

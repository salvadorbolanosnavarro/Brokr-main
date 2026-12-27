"""EasyBroker admite listados sin operación; propiedades.operacion es NOT NULL.

De 7,806 inmuebles de la cuenta real, 7 no tienen operación (borradores a
medias, uno llamado «Propiedad para etiquetas»). Antes esos 7 tiraban con un
23502 el lote de 50 que les tocara y detenían la migración completa: el paso
de propiedades moría tras guardar las 274 publicadas y nunca llegaba a los
7,500 restantes ni a los pasos siguientes.
"""
import ast
import pathlib
import unittest

JOB = pathlib.Path(__file__).resolve().parents[1] / "core" / "eb_migracion_job.py"


def _paso_propiedades() -> ast.FunctionDef:
    arbol = ast.parse(JOB.read_text(encoding="utf-8"))
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.AsyncFunctionDef) and nodo.name == "paso_propiedades":
            return nodo
    raise AssertionError("no encontré paso_propiedades")


class SinOperacionTests(unittest.TestCase):
    def setUp(self):
        self.fuente = ast.unparse(_paso_propiedades())

    def test_se_saltan_los_que_no_traen_operacion(self):
        self.assertIn("if not (full.get('operations') or [])", self.fuente)
        self.assertIn("sin_operacion.append(pid)", self.fuente)

    def test_el_salto_ocurre_antes_de_armar_la_fila(self):
        """Si se mapeara primero, la fila entraría al lote y lo tiraría igual."""
        i_salto = self.fuente.index("sin_operacion.append(pid)")
        i_mapeo = self.fuente.index("_eb_to_brokr(full")
        self.assertLess(i_salto, i_mapeo, "el salto debe ir antes del mapeo")

    def test_se_reportan_por_estatus(self):
        """Saltarlos en silencio dejaría un hueco invisible en el reporte 1 a 1."""
        self.assertIn("sin_operacion_{eb_status}", self.fuente)

    def test_el_reporte_los_resta_como_excluidos(self):
        """Sin esto el 1 a 1 diría «no cuadra» por los que se saltaron a propósito."""
        rep = (pathlib.Path(__file__).resolve().parents[1] / "core" / "eb_migracion_reporte.py").read_text()
        self.assertIn("sin_operacion_{s}", rep)
        self.assertIn("excluidos[('propiedades', s)]", rep.replace('"', "'"))

    def test_no_se_inventa_una_operacion(self):
        for inventado in ("'venta'", '"venta"', "'renta'", '"renta"'):
            self.assertNotIn(
                f"operacion'] = {inventado}", self.fuente,
                "no se debe rellenar una operación que EasyBroker no dio")


if __name__ == "__main__":
    unittest.main()

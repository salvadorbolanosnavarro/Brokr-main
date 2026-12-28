"""PostgREST rechaza un insert masivo cuyos objetos no traen las mismas llaves
(PGRST102). Pasó de verdad al importar 274 inmuebles: uno solo venía sin
descripción privada, así que le faltaba «notas» y tiró su lote de 50 completo.
"""
import unittest

from routers.easybroker_migration import lotes_por_llaves


CON_NOTA = {"org_id": "o", "eb_public_id": "EB-1", "titulo": "Casa", "notas": "privada"}
SIN_NOTA = {"org_id": "o", "eb_public_id": "EB-2", "titulo": "Depa"}


class LotesPorLlavesTests(unittest.TestCase):
    def test_separa_los_de_llaves_distintas(self):
        lotes = lotes_por_llaves([CON_NOTA, SIN_NOTA, CON_NOTA], 50)
        self.assertEqual(len(lotes), 2)
        for lote in lotes:
            llaves = {tuple(sorted(f)) for f in lote}
            self.assertEqual(len(llaves), 1, "un lote mezcló llaves distintas")

    def test_un_solo_raro_no_se_lleva_a_los_demas(self):
        """El caso real: 273 con nota y 1 sin ella."""
        filas = [{**CON_NOTA, "eb_public_id": f"EB-{i}"} for i in range(273)] + [SIN_NOTA]
        lotes = lotes_por_llaves(filas, 50)
        self.assertEqual(sum(len(l) for l in lotes), 274, "se perdió alguno")
        for lote in lotes:
            self.assertEqual(len({tuple(sorted(f)) for f in lote}), 1)
        solos = [l for l in lotes if l == [SIN_NOTA]]
        self.assertEqual(len(solos), 1, "el raro debe ir en su propio lote")

    def test_respeta_el_tamano_de_lote(self):
        filas = [{**CON_NOTA, "eb_public_id": f"EB-{i}"} for i in range(120)]
        lotes = lotes_por_llaves(filas, 50)
        self.assertEqual([len(l) for l in lotes], [50, 50, 20])

    def test_no_inventa_ni_borra_llaves(self):
        """No rellenar con None es el punto: un None borraría las notas que
        otro usuario de la organización trabajó en Broquer."""
        for lote in lotes_por_llaves([CON_NOTA, SIN_NOTA], 50):
            for fila in lote:
                self.assertNotIn(None, fila.values())
                self.assertIn(fila, (CON_NOTA, SIN_NOTA))

    def test_sin_filas_no_truena(self):
        self.assertEqual(lotes_por_llaves([], 50), [])


if __name__ == "__main__":
    unittest.main()

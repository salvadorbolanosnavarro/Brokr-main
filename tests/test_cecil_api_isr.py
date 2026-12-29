"""El ISR de la API de Cecil (cecil_api/isr.py) da lo mismo que la calculadora
de la app (calcISR en isr.html), escenario por escenario."""
import asyncio
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from cecil_api import isr

RAIZ = Path(__file__).resolve().parents[1]


def inpc_ficticio():
    """INPC creciente y determinista de 1982 a 2026; nov-2026 'aún no publicado'."""
    tabla, valor = {}, 0.05
    for anio in range(1982, 2028):
        for mes in range(1, 13):
            valor *= 1.0047 if anio > 1995 else 1.03
            tabla[f"{anio}-{mes}"] = {"valor": round(valor, 6), "anio": anio, "mes": mes, "fallback": False}
    tabla["2026-11"] = dict(tabla["2026-10"], fallback=True)
    return tabla


INPC = inpc_ficticio()
UDIS = {"2026-03-20": 8.61, "2026-12-15": 8.71, "2025-07-01": 8.45, "2027-03-15": 8.9}

# (formulario de isr.html, argumentos de la API)
ESCENARIOS = [
    ({"f-tipo": "casa", "f-venta": "$4,500,000", "f-compra": "$1,200,000", "f-mes-c": 6, "f-anio-c": 2008,
      "f-fecha-v": "2026-03-20", "f-mej": "", "f-com": "$150,000", "f-esc": "$60,000", "f-exp": "nose", "f-pri": "si",
      "f-pct-terreno": 25, "f-pct-const": 75, "f-forma-adq": "compra", "f-copro": "no"},
     {"tipo": "casa", "precio_venta": 4500000, "costo_adquisicion": 1200000, "mes_adquisicion": 6, "anio_adquisicion": 2008,
      "fecha_venta": "2026-03-20", "comision": 150000, "gastos_escrituracion": 60000, "exencion_casa": "no_se", "pct_terreno": 25}),
    # Exención parcial por rebasar 700,000 UDIS, venta en diciembre (INPC de noviembre aún no publicado).
    ({"f-tipo": "casa", "f-venta": "9000000", "f-compra": "2500000", "f-mes-c": 1, "f-anio-c": 2015,
      "f-fecha-v": "2026-12-15", "f-mej": "300000", "f-com": "", "f-esc": "", "f-exp": "no", "f-pri": "si",
      "f-pct-terreno": 20, "f-pct-const": 80, "f-forma-adq": "herencia", "f-copro": "no"},
     {"tipo": "casa", "precio_venta": 9000000, "costo_adquisicion": 2500000, "mes_adquisicion": 1, "anio_adquisicion": 2015,
      "fecha_venta": "2026-12-15", "mejoras": 300000, "exencion_casa": "aplica", "forma_adquisicion": "herencia"}),
    # Exención total.
    ({"f-tipo": "casa", "f-venta": "3000000", "f-compra": "900000", "f-mes-c": 3, "f-anio-c": 2010,
      "f-fecha-v": "2026-03-20", "f-mej": "", "f-com": "", "f-esc": "", "f-exp": "no", "f-pri": "si",
      "f-pct-terreno": 20, "f-pct-const": 80, "f-forma-adq": "compra", "f-copro": "no"},
     {"tipo": "casa", "precio_venta": 3000000, "costo_adquisicion": 900000, "mes_adquisicion": 3, "anio_adquisicion": 2010,
      "fecha_venta": "2026-03-20", "exencion_casa": "aplica"}),
    # Terreno en copropiedad, 2025 (tabla 2025 y Anexo 9 sin escalar).
    ({"f-tipo": "terreno", "f-venta": "2000000", "f-compra": "400000", "f-mes-c": 9, "f-anio-c": 2001,
      "f-fecha-v": "2025-07-01", "f-mej": "", "f-com": "50000", "f-esc": "", "f-exp": "nose", "f-pri": "si",
      "f-pct-terreno": 20, "f-pct-const": 80, "f-forma-adq": "compra", "f-copro": "si", "f-pct-copro": 50},
     {"tipo": "terreno", "precio_venta": 2000000, "costo_adquisicion": 400000, "mes_adquisicion": 9, "anio_adquisicion": 2001,
      "fecha_venta": "2025-07-01", "comision": 50000, "porcentaje_copropiedad": 50}),
    # Comercial con IVA, adquirido en viejos pesos (antes de 1993).
    ({"f-tipo": "comercial", "f-venta": "6000000", "f-compra": "150000000", "f-mes-c": 4, "f-anio-c": 1989,
      "f-fecha-v": "2026-03-20", "f-mej": "", "f-com": "", "f-esc": "", "f-exp": "nose", "f-pri": "si",
      "f-pct-terreno": 30, "f-pct-const": 70, "f-forma-adq": "compra", "f-copro": "no", "f-viejos-pesos": True},
     {"tipo": "comercial", "precio_venta": 6000000, "costo_adquisicion": 150000000, "mes_adquisicion": 4, "anio_adquisicion": 1989,
      "fecha_venta": "2026-03-20", "pct_terreno": 30, "viejos_pesos": True}),
    # Venta en 2027: Anexo 9 de 2026 escalado por inflación.
    ({"f-tipo": "casa", "f-venta": "5000000", "f-compra": "900000", "f-mes-c": 5, "f-anio-c": 2008,
      "f-fecha-v": "2027-03-15", "f-mej": "", "f-com": "", "f-esc": "", "f-exp": "si", "f-pri": "si",
      "f-pct-terreno": 20, "f-pct-const": 80, "f-forma-adq": "compra", "f-copro": "no"},
     {"tipo": "casa", "precio_venta": 5000000, "costo_adquisicion": 900000, "mes_adquisicion": 5, "anio_adquisicion": 2008,
      "fecha_venta": "2027-03-15", "exencion_casa": "ya_usada"}),
    # Anexo 9 por tiempo transcurrido: dic 2016 → mar 2026 son 9 años y 3 meses, no 10.
    ({"f-tipo": "terreno", "f-venta": "5000000", "f-compra": "1000000", "f-mes-c": 12, "f-anio-c": 2016,
      "f-fecha-v": "2026-03-20", "f-mej": "", "f-com": "", "f-esc": "", "f-exp": "nose", "f-pri": "si",
      "f-pct-terreno": 100, "f-pct-const": 0, "f-forma-adq": "compra", "f-copro": "no"},
     {"tipo": "terreno", "precio_venta": 5000000, "costo_adquisicion": 1000000, "mes_adquisicion": 12, "anio_adquisicion": 2016,
      "fecha_venta": "2026-03-20"}),
    # Pérdida: el piso del 10% y sin ISR.
    ({"f-tipo": "casa", "f-venta": "1000000", "f-compra": "1500000", "f-mes-c": 5, "f-anio-c": 2024,
      "f-fecha-v": "2026-03-20", "f-mej": "", "f-com": "", "f-esc": "", "f-exp": "si", "f-pri": "si",
      "f-pct-terreno": 20, "f-pct-const": 80, "f-forma-adq": "compra", "f-copro": "no"},
     {"tipo": "casa", "precio_venta": 1000000, "costo_adquisicion": 1500000, "mes_adquisicion": 5, "anio_adquisicion": 2024,
      "fecha_venta": "2026-03-20", "exencion_casa": "ya_usada"}),
]

NUMERICOS = ("propGravada", "venta", "compra", "compraCapturada", "aniosDeprec", "costoAct", "costoFinal", "depPct", "mej",
             "mejA", "com", "esc", "deducTotal", "ganTotal", "factor", "factorINPC", "factorTabla", "inpcAdq", "inpcVenta",
             "baseGrav", "ganAcum", "isrAcum", "isrTotal", "isrFederal", "isrEstatal", "anios", "tasaEfec", "tasaEfecPct",
             "LIMITE_EX", "ivaBase", "ivaMonto", "pctCopro", "mesEnajINPC", "anioEnajINPC")
LOGICOS = ("exenta", "exentaParcial", "pisoAplicado", "reconversion", "factorUsado", "inpcVentaFallback", "tipo")


@unittest.skipUnless(shutil.which("node"), "node no está instalado")
class IsrParidadTests(unittest.TestCase):
    def test_igual_que_la_calculadora_de_la_app(self):
        entrada = json.dumps([{"form": f, "inpc": INPC, "udis": UDIS} for f, _ in ESCENARIOS])
        salida = subprocess.run(["node", str(RAIZ / "tests" / "check_cecil_isr.cjs")], input=entrada,
                                capture_output=True, text=True, check=True, cwd=RAIZ)
        esperados = json.loads(salida.stdout)
        self.assertEqual(len(esperados), len(ESCENARIOS))

        async def inpc(anio, mes):
            return INPC[f"{anio}-{mes}"]

        async def udis(fecha):
            return UDIS[fecha]

        for (_, args), js in zip(ESCENARIOS, esperados):
            with self.subTest(args=args):
                self.assertNotIn("__error", js, js.get("__error"))
                py = asyncio.run(isr.calcular(args, inpc, udis))
                for campo in NUMERICOS:
                    self.assertAlmostEqual(float(py[campo]), float(js[campo]), places=4, msg=campo)
                for campo in LOGICOS:
                    self.assertEqual(py[campo], js[campo], campo)

        # Cubre lo que importa: exención total, parcial, pérdida, IVA y reconversión.
        self.assertTrue(any(e["exenta"] for e in esperados))
        self.assertTrue(any(e["exentaParcial"] for e in esperados))
        self.assertTrue(any(e["ganTotal"] <= 0 for e in esperados))
        self.assertTrue(any(e["ivaMonto"] > 0 for e in esperados))
        self.assertTrue(any(e["reconversion"] for e in esperados))
        self.assertTrue(any(e["inpcVentaFallback"] for e in esperados))


class Anexo9Tests(unittest.TestCase):
    def test_tablas_oficiales_y_escalado(self):
        async def inpc(anio, mes):
            return {"valor": {2025: 100.0, 2026: 104.0}[anio]}

        def f(mes_c, anio_c, mes_v, anio_v):
            return asyncio.run(isr.factor_tabla_sat(mes_c, anio_c, mes_v, anio_v, inpc))
        self.assertEqual(f(3, 2016, 6, 2025), 1.55)   # más de 9 hasta 10 años
        self.assertEqual(f(3, 2016, 6, 2026), 1.61)   # más de 10 hasta 11
        self.assertEqual(f(12, 2016, 3, 2026), 1.53)  # 9 años 3 meses, no 10
        self.assertEqual(f(3, 2016, 3, 2026), 1.53)   # 10 años exactos: "hasta 10"
        self.assertEqual(f(12, 2025, 3, 2026), 1.00)
        self.assertEqual(f(1, 1990, 1, 1990), 1.00)
        # Venta 2027: la fila del año anterior escalada por inflación.
        self.assertAlmostEqual(f(3, 2016, 6, 2027), 1.61 * 1.04)
        self.assertAlmostEqual(f(12, 2016, 3, 2027), 1.53 * 1.04)
        self.assertAlmostEqual(f(1, 2026, 6, 2027), 1.00 * 1.04)


class IsrValidacionTests(unittest.TestCase):
    def test_errores_claros(self):
        async def nada(*a):
            raise AssertionError("no debe consultar Banxico")
        with self.assertRaises(isr.ErrorISR):
            asyncio.run(isr.calcular({"precio_venta": 1, "costo_adquisicion": 1, "mes_adquisicion": 1,
                                      "anio_adquisicion": 1975, "fecha_venta": "2026-01-01"}, nada, nada))
        with self.assertRaises(isr.ErrorISR):
            asyncio.run(isr.calcular({"precio_venta": 0, "costo_adquisicion": 1}, nada, nada))


if __name__ == "__main__":
    unittest.main()

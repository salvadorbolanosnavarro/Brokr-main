"""ISR por la venta de un inmueble en México: réplica en servidor de la
calculadora de Cecil (función calcISR de isr.html).

La calculadora de la app corre en el navegador; la API necesita el mismo
resultado sin navegador. Esta réplica sigue calcISR línea por línea y
tests/test_cecil_api_isr.py la compara contra el JavaScript original en
varios escenarios: si alguien cambia isr.html sin cambiar esto, la prueba
truena. Las fuentes de INPC y UDIS son las mismas (Banxico SIE vía /api/inpc
y /api/udis).
"""
from __future__ import annotations

import math
from typing import Any, Awaitable, Callable, Optional

INF = math.inf

# Tarifa anual 2025 — art. 152 LISR (mismos valores 2024).
TABLA_ISR_2025 = [
    (0.01, 8952.49, 0, 0.0192), (8952.50, 75984.55, 171.88, 0.0640),
    (75984.56, 133536.07, 4461.94, 0.1088), (133536.08, 155229.80, 10723.55, 0.1600),
    (155229.81, 185852.57, 14194.54, 0.1792), (185852.58, 374837.88, 19682.13, 0.2136),
    (374837.89, 590795.99, 60049.40, 0.2352), (590796.00, 1127926.84, 110842.74, 0.3000),
    (1127926.85, 1503902.46, 271981.99, 0.3200), (1503902.47, 4511707.37, 392294.17, 0.3400),
    (4511707.38, INF, 1417164.67, 0.3500),
]
# Tarifa anual 2026 — Anexo 8 RMF 2026.
TABLA_ISR_2026 = [
    (0.01, 10135.11, 0, 0.0192), (10135.12, 86022.11, 194.59, 0.0640),
    (86022.12, 151176.19, 5051.37, 0.1088), (151176.20, 175735.66, 12140.13, 0.1600),
    (175735.67, 210403.69, 16069.64, 0.1792), (210403.70, 424353.97, 22282.14, 0.2136),
    (424353.98, 668840.14, 67981.92, 0.2352), (668840.15, 1276925.98, 125485.07, 0.3000),
    (1276925.99, 1702567.97, 307910.81, 0.3200), (1702567.98, 5107703.92, 444116.23, 0.3400),
    (5107703.93, INF, 1601862.46, 0.3500),
]

# Anexo 9 RMF 2025: fila i = más de i hasta i + 1 años transcurridos.
TABLA_ANEXO9_VENTA2025 = [
    1.00, 1.04, 1.09, 1.17, 1.26, 1.30, 1.34, 1.40, 1.48, 1.55,
    1.59, 1.64, 1.71, 1.77, 1.84, 1.91, 1.99, 2.12, 2.20, 2.28,
    2.37, 2.48, 2.58, 2.72, 2.85, 3.08, 3.42, 4.07, 4.69, 5.93,
    9.00, 9.92, 10.66, 11.87, 14.00, 17.79, 21.79, 29.32, 81.17, 165.86,
    275.19, 442.38, 767.06, 1611.16, 2108.40, 2694.53, 3275.37, 3854.37, 4607.30, 5932.67,
    6646.03, 7836.91, 9711.27, 10353.81, 10808.93, 11341.81, 11931.43, 12196.47, 12361.90, 12747.26,
    12874.06, 13389.11, 13625.13, 13959.86, 13859.38, 14606.89, 14662.76, 15010.93, 16056.63, 16166.00,
    17824.65, 20885.37, 21339.85, 20610.95, 23989.58, 28776.18, 31744.77, 35110.76, 37863.23, 40201.40,
    47361.95, 53394.50, 69086.78, 87055.54, 96939.58, 103894.88, 106641.00, 105302.41, 112390.07, 138269.37,
    147487.33, 147487.33, 155888.50, 167714.53, 157350.15, 139222.25,
]

# Anexo 9 RMF 2026 (DOF 17/jul/2026), mismas filas.
TABLA_ANEXO9_VENTA2026 = [
    1.00, 1.04, 1.08, 1.13, 1.22, 1.30, 1.35, 1.39, 1.45, 1.53,
    1.61, 1.65, 1.70, 1.78, 1.83, 1.91, 1.98, 2.07, 2.20, 2.28,
    2.37, 2.46, 2.57, 2.68, 2.82, 2.96, 3.20, 3.55, 4.22, 4.87,
    6.15, 9.34, 10.29, 11.06, 12.32, 14.53, 18.47, 22.62, 30.43, 84.25,
    172.15, 285.63, 459.15, 796.14, 1672.24, 2188.34, 2796.68, 3399.54, 4000.50, 4781.98,
    6157.59, 6898.00, 8134.03, 10079.45, 10746.36, 11218.73, 11771.81, 12383.78, 12658.88, 12830.57,
    13230.55, 13362.16, 13896.73, 14141.70, 14489.13, 14384.83, 15160.69, 15218.67, 15580.04, 16665.39,
    16778.90, 18500.43, 21677.19, 22148.91, 21392.37, 24899.10, 29867.17, 32948.31, 36441.92, 39298.74,
    41725.55, 49157.59, 55418.85, 71706.07, 90356.08, 100614.85, 107833.85, 110684.08, 109294.74, 116651.12,
    143511.58, 153079.01, 153079.01, 161798.71, 174073.09, 163315.76, 144500.58,
]

FuenteINPC = Callable[[int, int], Awaitable[dict]]   # (anio, mes) → {valor, anio, mes, fallback}
FuenteUDIS = Callable[[str], Awaitable[float]]       # fecha ISO → valor


class ErrorISR(ValueError):
    pass


def _js_round(x: float) -> float:
    """Math.round de JavaScript (redondea .5 hacia arriba)."""
    return math.floor(x + 0.5)


def tabla_isr(anio_venta: int):
    if anio_venta <= 2025:
        return TABLA_ISR_2025
    return TABLA_ISR_2026


def tarifa_al_mes(anio_venta: int, mes_venta: int):
    """Art. 126 LISR: tarifa mensual × número de mes de la firma."""
    m = max(1, min(12, int(mes_venta or 12)))
    salida = []
    for i, (li, ls, cf, tasa) in enumerate(tabla_isr(anio_venta)):
        salida.append((
            0.01 if i == 0 else _js_round(li / 12 * m * 100) / 100,
            INF if ls == INF else _js_round(ls / 12 * m * 100) / 100,
            _js_round(cf / 12 * m * 100) / 100,
            tasa,
        ))
    return salida


def tabla_progresiva(tabla, base: float) -> float:
    if base <= 0:
        return 0
    fila = tabla[0]
    for t in tabla:
        if base >= t[0]:
            fila = t
    return fila[2] + max(0, base - fila[0]) * fila[3]


def anios_transcurridos(mes_c: int, anio_c: int, mes_v: int, anio_v: int) -> int:
    meses = (anio_v - anio_c) * 12 + (mes_v - mes_c)
    return max(1, min(20, math.floor(meses / 12)))


async def factor_tabla_sat(mes_c: int, anio_c: int, mes_v: int, anio_v: int, inpc: FuenteINPC) -> float:
    """Anexo 9 por tiempo transcurrido (N años exactos caen en "hasta N años")."""
    fila = math.ceil(((anio_v - anio_c) * 12 + (mes_v - mes_c)) / 12) - 1
    if fila <= 0:
        return 1.00
    anio_tabla = 2026 if anio_v >= 2026 else 2025
    tabla = TABLA_ANEXO9_VENTA2026 if anio_tabla == 2026 else TABLA_ANEXO9_VENTA2025
    idx = fila - (anio_v - anio_tabla)
    if idx < 0 or idx >= len(tabla):
        return 1.00
    base = tabla[idx]
    if anio_v == anio_tabla:
        return base
    try:
        inpc_base = (await inpc(anio_tabla - 1, 12))["valor"]
        ref = (await inpc(anio_v - 1, 12))["valor"]
        return base * (ref / inpc_base)
    except Exception:
        return base


async def calcular(d: dict, inpc: FuenteINPC, udis: FuenteUDIS) -> dict[str, Any]:
    """Mismo cálculo que calcISR. `d` usa las llaves del formulario de la API
    (ver ops_acm_isr.isr_calcular). Regresa las mismas cifras que _isrData."""
    tipo = d.get("tipo") or "casa"
    venta = float(d.get("precio_venta") or 0)
    compra = float(d.get("costo_adquisicion") or 0)
    mes_c = int(d.get("mes_adquisicion") or 0)
    anio_c = int(d.get("anio_adquisicion") or 0)
    fecha_v = str(d.get("fecha_venta") or "")
    mej = float(d.get("mejoras") or 0)
    com = float(d.get("comision") or 0)
    esc = float(d.get("gastos_escrituracion") or 0)
    forma = d.get("forma_adquisicion") or "compra"

    if not venta or not compra:
        raise ErrorISR("Ingresa el precio de venta y el costo de adquisición.")
    pct_copro = 100
    if d.get("porcentaje_copropiedad"):
        pct_copro = max(1, min(99, int(d["porcentaje_copropiedad"])))
        p = pct_copro / 100
        venta, compra, mej, com, esc = venta * p, compra * p, mej * p, com * p, esc * p
    if not anio_c or anio_c < 1950 or anio_c > 2030:
        raise ErrorISR("Ingresa un año de adquisición válido.")
    if not mes_c:
        raise ErrorISR("Indica el mes en que el vendedor adquirió el inmueble.")
    try:
        anio_v, mes_v, _dia = (int(x) for x in fecha_v.split("-"))
    except ValueError:
        raise ErrorISR("Indica la fecha de firma de la escritura (AAAA-MM-DD).")
    if anio_c < 1982:
        raise ErrorISR("Para inmuebles adquiridos antes de 1982 el notario usa avalúo histórico + factor del Anexo 9; esta calculadora no cubre ese caso.")

    inpc_adq = (await inpc(anio_c, mes_c))["valor"]
    mes_ant, anio_ant = mes_v - 1, anio_v
    if mes_ant < 1:
        mes_ant, anio_ant = 12, anio_v - 1
    enaj = await inpc(anio_ant, mes_ant)
    inpc_venta = enaj["valor"]
    valor_udis = await udis(fecha_v) if tipo == "casa" else None

    factor_inpc = math.floor((inpc_venta / inpc_adq) * 10000) / 10000
    anios = anios_transcurridos(mes_c, anio_c, mes_v, anio_v)
    factor_tabla = await factor_tabla_sat(mes_c, anio_c, mes_v, anio_v, inpc)
    factor = max(factor_inpc, factor_tabla)
    factor_usado = "tabla" if factor == factor_tabla and factor_tabla > factor_inpc else "inpc"

    reconversion = anio_c < 1993 and d.get("viejos_pesos", True) is not False
    compra_capturada = compra
    if reconversion:
        compra = compra / 1000

    meses_tenencia = (anio_v - anio_c) * 12 + (mes_v - mes_c)
    anios_deprec = max(1, math.floor(meses_tenencia / 12))
    dep_pct = min(0.80, anios_deprec * 0.03)

    detalle_terreno = None
    if tipo == "terreno":
        costo_act = compra * factor
    else:
        pct_t = (int(d.get("pct_terreno") or 20)) / 100
        pct_c = 1 - pct_t
        val_t, val_c = compra * pct_t, compra * pct_c
        val_c_dep = val_c * (1 - dep_pct)
        terreno_act, const_act = val_t * factor, val_c_dep * factor
        costo_act = terreno_act + const_act
        detalle_terreno = {"pctT": pct_t, "pctC": pct_c, "valT": val_t, "valC": val_c, "anosConst": anios_deprec,
                           "depPct": dep_pct, "valCDep": val_c_dep, "terrenoAct": terreno_act, "constAct": const_act}

    piso = venta * 0.10
    piso_aplicado = costo_act < piso
    costo_final = max(costo_act, piso)
    mej_a = mej * (1 - dep_pct) * factor
    deduc_total = costo_final + mej_a + com + esc
    gan_total = venta - deduc_total

    limite_ex = 700000 * valor_udis if (tipo == "casa" and valor_udis) else 0
    base_grav = isr_total = gan_acum = isr_acum = tasa_efec = 0.0
    exenta = exenta_parcial = False
    prop_gravada = 1.0
    exencion = d.get("exencion_casa") or "no_se"   # no_se | aplica | ya_usada
    if gan_total <= 0:
        nota = "Pérdida fiscal — sin ISR. Deducible en declaración anual (art. 121 LISR)."
    elif tipo == "casa":
        if exencion == "aplica":
            if venta <= limite_ex:
                exenta = True
                nota = "Exención total: el precio no rebasa 700,000 UDIS (art. 93 fr. XIX LISR)."
            else:
                exenta_parcial = True
                prop_gravada = (venta - limite_ex) / venta
                base_grav = gan_total * prop_gravada
                nota = "Exención parcial: el precio rebasa 700,000 UDIS; solo grava la ganancia del excedente (art. 93 fr. XIX)."
        elif exencion == "ya_usada":
            base_grav = gan_total
            nota = "Exención no aplicable: ya utilizada en los últimos 3 años (art. 93 fr. XIX LISR)."
        else:
            base_grav = gan_total
            nota = "No confirmada exención — verificar historial con el vendedor."
    else:
        base_grav = gan_total
        nota = ""

    if base_grav > 0:
        tabla = tarifa_al_mes(anio_v, mes_v)
        gan_acum = base_grav / anios
        isr_acum = tabla_progresiva(tabla, gan_acum)
        tasa_efec = isr_acum / gan_acum if gan_acum > 0 else 0
        isr_total = isr_acum * anios

    isr_estatal = min(base_grav * 0.05, isr_total) if base_grav > 0 else 0
    isr_federal = max(0, isr_total - isr_estatal)
    tasa_efec_pct = (isr_total / base_grav) * 100 if base_grav > 0 else 0

    iva_base = iva_monto = 0.0
    if tipo == "comercial":
        pct_c_iva = (int(d.get("pct_construccion") or (100 - int(d.get("pct_terreno") or 20)) or 80)) / 100
        iva_base = venta * pct_c_iva
        iva_monto = iva_base * 0.16

    return {
        "propGravada": prop_gravada, "tipo": tipo, "formaAdq": forma, "pctCopro": pct_copro,
        "venta": venta, "compra": compra, "compraCapturada": compra_capturada, "reconversion": reconversion,
        "aniosDeprec": anios_deprec, "costoAct": costo_act, "costoFinal": costo_final, "pisoAplicado": piso_aplicado,
        "depPct": dep_pct, "mej": mej, "mejA": mej_a, "com": com, "esc": esc, "deducTotal": deduc_total,
        "deducFinal": deduc_total, "ganTotal": gan_total, "factor": factor, "factorINPC": factor_inpc,
        "factorTabla": factor_tabla, "factorUsado": factor_usado, "inpcAdq": inpc_adq, "inpcVenta": inpc_venta,
        "mesC": mes_c, "anioC": anio_c, "mesV": mes_v, "anioV": anio_v,
        "mesEnajINPC": enaj.get("mes"), "anioEnajINPC": enaj.get("anio"), "inpcVentaFallback": bool(enaj.get("fallback")),
        "baseGrav": base_grav, "ganAcum": gan_acum, "isrAcum": isr_acum, "isrTotal": isr_total,
        "isrFederal": isr_federal, "isrEstatal": isr_estatal, "anios": anios, "tasaEfec": tasa_efec,
        "tasaEfecPct": tasa_efec_pct, "exenta": exenta, "exentaParcial": exenta_parcial, "nota": nota,
        "LIMITE_EX": limite_ex, "valorUDIS": valor_udis, "debugTerreno": detalle_terreno,
        "ivaBase": iva_base, "ivaMonto": iva_monto,
    }


def resumen(r: dict[str, Any]) -> dict[str, Any]:
    """Salida legible para la API (nombres en español, montos redondeados)."""
    m = lambda x: round(float(x or 0), 2)  # noqa: E731
    return {
        "isr_total": m(r["isrTotal"]), "isr_federal": m(r["isrFederal"]), "isr_estatal": m(r["isrEstatal"]),
        "iva": m(r["ivaMonto"]), "exenta": r["exenta"], "exenta_parcial": r["exentaParcial"], "nota": r["nota"],
        "ganancia": m(r["ganTotal"]), "base_gravable": m(r["baseGrav"]), "tasa_efectiva_pct": round(r["tasaEfecPct"], 2),
        "deducciones": {"costo_actualizado": m(r["costoAct"]), "costo_final": m(r["costoFinal"]),
                        "piso_10_pct_aplicado": r["pisoAplicado"], "mejoras_actualizadas": m(r["mejA"]),
                        "comision": m(r["com"]), "escrituracion": m(r["esc"]), "total": m(r["deducTotal"])},
        "actualizacion": {"factor": r["factor"], "factor_inpc": r["factorINPC"], "factor_anexo9": round(r["factorTabla"], 4),
                          "factor_usado": r["factorUsado"], "inpc_adquisicion": r["inpcAdq"], "inpc_venta": r["inpcVenta"],
                          "inpc_venta_mes": r["mesEnajINPC"], "inpc_venta_anio": r["anioEnajINPC"],
                          "inpc_venta_es_ultimo_publicado": r["inpcVentaFallback"]},
        "anios_transcurridos": r["anios"], "depreciacion_pct": round(r["depPct"] * 100, 2),
        "limite_exencion_700k_udis": m(r["LIMITE_EX"]), "udis": r["valorUDIS"],
        "porcentaje_copropiedad": r["pctCopro"], "reconversion_viejos_pesos": r["reconversion"],
        "aviso": "Estimación orientativa con valores oficiales de Banxico; el cálculo definitivo lo hace el notario.",
    }

"""Prueba de navegador: comisión en monto fijo, % compartido y ficha (EB-FIJO01, EB-MODULO)."""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness import ORG_ID, USER_ID, FakeDB, instalar_mocks, nueva_pagina, servir_repo  # noqa: E402
from core.easybroker_mapping import _eb_to_brokr  # noqa: E402
from tests.test_easybroker_comisiones import RENTA, MODULO, FIJO  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp")
fallas, guardados = [], []


def check(cond, msg):
    print(("OK   " if cond else "FALLA ") + msg)
    if not cond:
        fallas.append(msg)


AMBAS = {**RENTA, "public_id": "EB-AMBAS", "title": "Venta y renta", "operations": MODULO["operations"] + RENTA["operations"]}
DETALLES = {**MODULO, "collaboration_notes": "Sujeto a verificación", "maintenance_amount": 4230.93, "maintenance_currency": "MXN",
            "rental_maintenance_included": False, "floors": 2, "uncovered_space": 22.87, "age": "new_construction"}
FILAS = [{**_eb_to_brokr(eb, USER_ID), "id": f"{i}1111111-1111-1111-1111-111111111111", "org_id": ORG_ID,
          "created_at": "2026-12-26T19:47:08Z"} for i, eb in enumerate((FIJO, DETALLES, AMBAS), start=1)]
IDS = {f["eb_public_id"]: f["id"] for f in FILAS}


def api(method, path, q, body):
    if method == "PATCH" and path.startswith("/propiedades/"):
        guardados.append(body)
        fila = next(f for f in db.t["propiedades"] if f["id"] == path.rsplit("/", 1)[1])
        fila.update(body)
        return (200, [fila])
    return None


db = FakeDB({"propiedades": FILAS})
srv, base = servir_repo()
with sync_playwright() as pw:
    br = pw.chromium.launch(executable_path="/opt/pw-browsers/chromium")
    page, errores = nueva_pagina(br, base, ancho=1280, alto=900)
    instalar_mocks(page, db, api)

    def ficha(eb):
        page.goto(f"{base}/propiedades.html?id={IDS[eb]}")
        page.wait_for_selector(".bk-datos", timeout=15000)
        page.locator(".bk-datos").first.scroll_into_view_if_needed()
        return page.locator("body").inner_text()

    def editar(eb):
        page.goto(base + "/propiedades.html")
        page.wait_for_selector(".prop-card", timeout=15000)
        page.evaluate(f"openPropForm('{IDS[eb]}')")
        page.wait_for_selector("#prop-modal #pf-comision input", state="attached")

    def guardar():
        n = len(guardados)
        page.locator("#prop-modal .pf-save-btn >> visible=true").click(timeout=8000)
        page.wait_for_function("document.getElementById('prop-modal').style.display === 'none'", timeout=8000)
        return guardados[n]

    t = ficha("EB-FIJO01")
    check("$50,000 MXN" in t and "Sí, 50%" in t, "ficha EB-FIJO01: $50,000 y comparte 50%")
    page.screenshot(path=str(OUT / "ficha-EB-FIJO01.png"))
    t = ficha("EB-MODULO")
    check("Fraccionamiento Los Ejemplos, módulo 70, núm. 61" in t and "3%" in t and "No indicado" in t, "ficha EB-MODULO")
    for dato in ("$4,230.93", "22.87 m²", "Nuevo / a estrenar", "Pisos del edificio", "Sujeto a verificación"):
        check(dato in t, f"ficha muestra {dato}")
    page.screenshot(path=str(OUT / "ficha-EB-MODULO.png"), full_page=True)
    check("Venta: 3% · Renta: 1 mes" in ficha("EB-AMBAS"), "ficha con venta y renta muestra las dos comisiones")

    editar("EB-FIJO01")
    check(page.input_value("#pf-com-venta") == "50000" and page.input_value("#pf-com-venta-u") == "MXN", "formulario carga monto fijo")
    check(not page.locator("#pf-com-renta").is_visible(), "sin renta no se pide comisión de renta")
    page.locator("#pf-comision").scroll_into_view_if_needed()
    page.screenshot(path=str(OUT / "form-monto-fijo.png"))
    d = guardar()
    check((d["comision_venta_monto"], d["comision_venta_moneda"], d["comision_venta_pct"], d["comision_compartida_pct"]) == (50000, "MXN", None, 50),
          "guardar sin tocar conserva $50,000 y 50%")
    check("fecha_alta" not in d and d["exclusiva"] == "si", "guardar no toca la fecha de alta ni la exclusiva")

    editar("EB-FIJO01")
    page.fill("#pf-com-venta", "4.25")
    page.select_option("#pf-com-venta-u", "")
    page.select_option("#pf-comp-sel", "no")
    check(not page.locator("#pf-comp-pct").is_visible(), "si no comparte se oculta el porcentaje")
    d = guardar()
    check((d["comision_venta_pct"], d["comision_venta_monto"], d["comision_compartida"], d["comision_compartida_pct"]) == (4.25, None, False, None),
          "cambiar de monto fijo a porcentaje")

    editar("EB-MODULO")
    d = guardar()
    check((d["condiciones_compartir"], float(d["mantenimiento"]), d["mantenimiento_incluido"], d["pisos_edificio"], d["m2_superficie_no_cubierta"],
           d["condicion"]) == ("Sujeto a verificación", 4230.93, "no", 2, 22.87, "nuevo"), "guardar conserva los detalles de EasyBroker")

    editar("EB-AMBAS")
    d = guardar()
    check((d["comision_venta_pct"], d["comision_renta_meses"]) == (3, 1), "venta y renta: guardar conserva las dos comisiones")

    page.goto(base + "/estadisticas.html")
    page.wait_for_function("typeof props !== 'undefined' && props.length === 3", timeout=15000)
    check(page.evaluate("bkComision.estimada({operacion:'venta',precio:600000,comision_venta_monto:50000})") == 50000, "estadísticas cuenta el monto fijo")
    check(page.evaluate("props.every(p => p.created_at === p.fecha_alta)"), "estadísticas usa la fecha original de alta")
    errs = [e for e in errores if "Failed to load resource" not in e]
    check(not errs, "sin errores JS" + ("" if not errs else ": " + " | ".join(errs[:4])))
    br.close()
srv.shutdown()
print("\nRESULTADO:", "TODO BIEN" if not fallas else f"{len(fallas)} FALLAS")
sys.exit(1 if fallas else 0)

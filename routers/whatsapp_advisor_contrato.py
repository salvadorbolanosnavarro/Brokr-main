"""Contratos dictados por WhatsApp (modo asesor).

El asesor le dice a Cecilia, por texto o nota de voz — por ejemplo, mientras
maneja — "hazme un contrato de arrendamiento para ...". Cecilia va juntando
los datos en un BORRADOR que vive en la conversación (``asesor_ctx.contrato``)
y no en el historial: así lo que dictó hace tres notas de voz no se pierde
aunque el historial se recorte. Cada vez que guarda datos le dice qué falta;
cuando ya no falta nada, arma el contrato con el MISMO generar_contrato.py del
módulo de Contratos (texto legal revisado, no se duplica), lo convierte a PDF
con el mismo convertidor que usan las firmas y se lo manda por WhatsApp,
listo para imprimir.

Los datos obligatorios son los mismos que exige el formulario de
contratos.html: si el formulario no deja generar sin ellos, Cecilia tampoco.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger("broquer.whatsapp2.contrato")
_RAIZ = Path(__file__).resolve().parents[1]

TIPOS = {"arrendamiento": "Contrato de arrendamiento",
         "promesa": "Promesa de compraventa"}

# ── Datos que Cecilia sabe pedir ──────────────────────────────────────────
# (llave, cómo se lo pregunta al asesor). El orden es el orden en que conviene
# pedirlos de viva voz: primero el inmueble, luego las personas, luego dinero.
_INMUEBLE = [
    ("calle_inmueble", "calle del inmueble"),
    ("num_ext_inmueble", "número exterior del inmueble"),
    ("colonia_inmueble", "colonia del inmueble"),
    ("cp_inmueble", "código postal del inmueble"),
    ("municipio_inmueble", "municipio o ciudad del inmueble"),
    ("estado_inmueble", "estado del inmueble"),
]

OBLIGATORIOS: dict[str, list[tuple[str, str]]] = {
    "arrendamiento": _INMUEBLE + [
        ("destino_uso", "para qué se va a usar (casa habitación, departamento, local, oficina, bodega)"),
        ("nombre_arrendador", "nombre completo del arrendador (dueño)"),
        ("nombre_arrendatario", "nombre completo del arrendatario (inquilino)"),
        ("nombre_obligado_solidario", "nombre completo del obligado solidario (aval)"),
        ("calle_os", "calle del domicilio del obligado solidario"),
        ("municipio_os", "municipio del obligado solidario"),
        ("estado_os", "estado del obligado solidario"),
        ("fecha_inicio", "fecha de inicio del contrato"),
        ("fecha_fin", "fecha de término o el plazo en meses"),
        ("renta_mensual", "renta mensual"),
        ("deposito_garantia", "depósito en garantía"),
        ("dia_pago", "día límite de pago de cada mes"),
        ("forma_pago", "forma de pago de la renta (transferencia, depósito, cheque o efectivo)"),
    ],
    "promesa": _INMUEBLE + [
        ("nombre_vendedor", "nombre completo del vendedor"),
        ("nombre_comprador", "nombre completo del comprador"),
        ("calle_comprador", "calle del domicilio del comprador"),
        ("municipio_comprador", "municipio del comprador"),
        ("estado_comprador", "estado del comprador"),
        ("precio_total", "precio total de venta"),
        ("monto_arras", "monto de arras o enganche"),
        ("fecha_limite_escritura", "fecha límite para firmar la escritura"),
    ],
}

# Domicilio de la parte dueña: obligatorio salvo que viva en el mismo inmueble.
_DOMICILIO_DUENO = {
    "arrendamiento": ("arrendador", "arrendador_mismo_domicilio", [
        ("calle_arrendador", "calle del domicilio del arrendador (o dime si vive en el mismo inmueble)"),
        ("municipio_arrendador", "municipio del arrendador"),
        ("estado_arrendador", "estado del arrendador"),
    ]),
    "promesa": ("vendedor", "vendedor_mismo_domicilio", [
        ("calle_vendedor", "calle del domicilio del vendedor (o dime si vive en el mismo inmueble)"),
        ("municipio_vendedor", "municipio del vendedor"),
        ("estado_vendedor", "estado del vendedor"),
    ]),
}

# Lo que no es obligatorio pero vale la pena mencionar una vez.
OPCIONALES = {
    "arrendamiento": "testigos, número interior, sexo de cada parte (si no, se infiere del nombre), "
                     "pena por día de retraso (si no, $500), ciudad de firma, inmueble que respalda "
                     "al obligado solidario",
    "promesa": "forma de pago del saldo (si no, efectivo), testigos, número de escritura, notario, "
               "datos de registro, pena convencional (si no, igual a las arras), cuenta y banco del "
               "vendedor, fecha de firma (si no, hoy)",
}

_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]
_NUMS = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE", "DIEZ",
         "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE", "DIECISÉIS", "DIECISIETE", "DIECIOCHO",
         "DIECINUEVE", "VEINTE", "VEINTIUNO", "VEINTIDÓS", "VEINTITRÉS", "VEINTICUATRO"]

_SI = {"si", "sí", "true", "1", "yes", "s"}


# ── Utilidades puras ──────────────────────────────────────────────────────
def _txt(v: Any) -> str:
    if v is None or isinstance(v, bool):
        return ""
    return str(v).strip()


def _si(v: Any) -> bool:
    return v is True or _txt(v).lower() in _SI


def monto(v: Any) -> float | None:
    """'15 mil', '$15,000', '1.2 millones', 15000 → número. None si no se entiende."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v > 0 else None
    s = str(v).lower().replace("$", "").replace("mxn", "").replace("pesos", "").strip()
    mult = 1.0
    if "millon" in s or "millón" in s:
        mult = 1_000_000.0
        s = re.sub(r"mill[oó]n(es)?", "", s)
    elif re.search(r"\bmil\b", s):
        mult = 1_000.0
        s = re.sub(r"\bmil\b", "", s)
    s = s.replace(",", "").replace(" ", "")
    try:
        n = float(s) * mult if s else (mult if mult > 1 else 0)
    except ValueError:
        return None
    return n if n > 0 else None


def fecha_iso(v: Any) -> str:
    """Acepta AAAA-MM-DD (lo que debe mandar el modelo). Devuelve '' si no es válida."""
    s = _txt(v)[:10]
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError:
        return ""


def _sumar_meses(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    anio, mes = d.year + m // 12, m % 12 + 1
    dias_mes = [31, 29 if (anio % 4 == 0 and (anio % 100 != 0 or anio % 400 == 0)) else 28,
                31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mes - 1]
    return date(anio, mes, min(d.day, dias_mes))


def plazo_escrito(inicio: str, fin: str) -> str:
    """Igual que calcularPlazo() de contratos.html: 'UN AÑO', 'SEIS MESES'."""
    try:
        d1, d2 = date.fromisoformat(inicio), date.fromisoformat(fin)
    except ValueError:
        return ""
    # Un plazo del 1 de enero al 31 de diciembre son DOCE meses, no once.
    if (d2 + timedelta(days=1)).day == d1.day:
        d2 = d2 + timedelta(days=1)
    meses = (d2.year - d1.year) * 12 + (d2.month - d1.month)
    if meses <= 0:
        return ""
    if meses % 12 == 0:
        anios = meses // 12
        return f"{_NUMS[anios] if anios < len(_NUMS) else anios} {'AÑO' if anios == 1 else 'AÑOS'}"
    return f"{_NUMS[meses] if meses < len(_NUMS) else meses} {'MES' if meses == 1 else 'MESES'}"


def fecha_hablada(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return iso
    return f"{d.day} de {_MESES[d.month - 1]} de {d.year}"


def _mpio_est(m: str, e: str) -> str:
    m, e = _txt(m), _txt(e)
    return f"{m}, {e}" if m and e else (m or e)


def _direccion(d: dict, pre: str, con_colonia: bool = True) -> str:
    partes = []
    if _txt(d.get(f"calle_{pre}")):
        partes.append(_txt(d.get(f"calle_{pre}")))
    if _txt(d.get(f"num_ext_{pre}")):
        partes.append("No. " + _txt(d.get(f"num_ext_{pre}")))
    if _txt(d.get(f"num_int_{pre}")):
        partes.append("Int. " + _txt(d.get(f"num_int_{pre}")))
    if con_colonia:
        if _txt(d.get(f"colonia_{pre}")):
            partes.append("Col. " + _txt(d.get(f"colonia_{pre}")))
        if _txt(d.get(f"cp_{pre}")):
            partes.append("C.P. " + _txt(d.get(f"cp_{pre}")))
        me = _mpio_est(d.get(f"municipio_{pre}"), d.get(f"estado_{pre}"))
        if me:
            partes.append(me)
    return ", ".join(partes)


_COPIA_DOMICILIO = ("calle", "num_ext", "num_int", "colonia", "cp", "municipio", "estado")


def _con_domicilio_copiado(datos: dict, tipo: str) -> dict:
    d = dict(datos)
    parte, flag, _ = _DOMICILIO_DUENO[tipo]
    if _si(d.get(flag)):
        for campo in _COPIA_DOMICILIO:
            d[f"{campo}_{parte}"] = d.get(f"{campo}_inmueble") or ""
    return d


def _con_fecha_fin(datos: dict) -> dict:
    """Si dictó 'por un año' en vez de la fecha de término, se calcula."""
    d = dict(datos)
    if not fecha_iso(d.get("fecha_fin")) and fecha_iso(d.get("fecha_inicio")):
        try:
            meses = int(float(_txt(d.get("plazo_meses")) or 0))
        except ValueError:
            meses = 0
        if meses > 0:
            # "Por un año desde el 1 de enero" termina el 31 de diciembre, no el 1 de enero.
            ini = date.fromisoformat(fecha_iso(d["fecha_inicio"]))
            d["fecha_fin"] = (_sumar_meses(ini, meses) - timedelta(days=1)).isoformat()
    return d


def faltantes(tipo: str, datos: dict) -> list[str]:
    """Lo que falta, en el orden en que conviene preguntarlo."""
    if tipo not in OBLIGATORIOS:
        return ["tipo de contrato (arrendamiento o promesa de compraventa)"]
    d = _con_fecha_fin(_con_domicilio_copiado(datos, tipo))
    faltan = []
    campos = list(OBLIGATORIOS[tipo])
    _, flag, domicilio = _DOMICILIO_DUENO[tipo]
    if not _si(d.get(flag)):
        # El domicilio del dueño va justo después de su nombre.
        nombre = "nombre_arrendador" if tipo == "arrendamiento" else "nombre_vendedor"
        i = next(i for i, (k, _) in enumerate(campos) if k == nombre) + 1
        campos[i:i] = domicilio
    for llave, pregunta in campos:
        v = d.get(llave)
        if llave in ("renta_mensual", "deposito_garantia", "precio_total", "monto_arras"):
            ok = monto(v) is not None
        elif llave.startswith("fecha_"):
            ok = bool(fecha_iso(v))
        else:
            ok = bool(_txt(v))
        if not ok:
            faltan.append(pregunta)
    return faltan


def problemas(tipo: str, datos: dict) -> list[str]:
    """Datos que sí están pero no cuadran (para no imprimir un contrato malo)."""
    d = _con_fecha_fin(datos)
    malos = []
    if tipo == "arrendamiento":
        ini, fin = fecha_iso(d.get("fecha_inicio")), fecha_iso(d.get("fecha_fin"))
        if ini and fin and fin <= ini:
            malos.append("la fecha de término tiene que ser después de la de inicio")
        dia = _txt(d.get("dia_pago"))
        if dia and (not dia.isdigit() or not 1 <= int(dia) <= 31):
            malos.append("el día de pago tiene que ser un número del 1 al 31")
    if tipo == "promesa":
        precio, arras = monto(d.get("precio_total")), monto(d.get("monto_arras"))
        if precio and arras and arras >= precio:
            malos.append("las arras no pueden ser iguales o mayores que el precio")
    return malos


def datos_para_generador(tipo: str, borrador: dict, hoy: date, pais: str = "MX") -> dict:
    """Del borrador dictado a las llaves exactas que espera generar_contrato.py
    (las mismas que arma contratos.html)."""
    d = _con_fecha_fin(_con_domicilio_copiado(borrador, tipo))
    for k in list(d):
        if isinstance(d[k], str):
            d[k] = d[k].strip()
    d["pais"] = pais
    for sexo in ("sexo_arrendador", "sexo_arrendatario", "sexo_os", "sexo_vendedor", "sexo_comprador"):
        d[sexo] = "F" if _txt(d.get(sexo)).upper().startswith("F") else "M"
    d["municipio_estado_inmueble"] = _mpio_est(d.get("municipio_inmueble"), d.get("estado_inmueble"))

    if tipo == "arrendamiento":
        ini, fin = fecha_iso(d.get("fecha_inicio")), fecha_iso(d.get("fecha_fin"))
        d["fecha_inicio"], d["fecha_fin"], d["fecha_fin_iso"] = ini, fin, fin
        d["fecha_contrato"] = fecha_iso(d.get("fecha_contrato")) or ini
        d["duracion"] = d["plazo_contrato"] = plazo_escrito(ini, fin)
        d["destino_uso"] = d["destino_inmueble"] = _txt(d.get("destino_uso")).upper()
        d["direccion_inmueble"] = _direccion(d, "inmueble")
        for pre, combo in (("arrendador", "municipio_estado_arrendador"), ("os", "municipio_estado_os"),
                           ("inm_os", "municipio_estado_inm_os")):
            d[combo] = _mpio_est(d.get(f"municipio_{pre}"), d.get(f"estado_{pre}"))
        d["domicilio_arrendador"] = _direccion(d, "arrendador")
        d["domicilio_obligado_solidario"] = _direccion(d, "os")
        d["inmueble_os"] = _direccion(d, "inm_os")
        d["renta_mensual"] = monto(d.get("renta_mensual"))
        d["deposito_garantia"] = monto(d.get("deposito_garantia"))
        pena = monto(d.get("pena_dia_num")) or 500
        d["pena_dia_num"] = d["pena_retencion"] = pena
        d["dia_pago"] = _txt(d.get("dia_pago")) or "1"
        d["forma_pago"] = _txt(d.get("forma_pago")).upper()
    else:
        d["fecha_contrato"] = fecha_iso(d.get("fecha_contrato")) or hoy.isoformat()
        d["fecha_limite_escritura"] = fecha_iso(d.get("fecha_limite_escritura"))
        d["direccion_inmueble"] = _direccion(d, "inmueble", con_colonia=False)
        d["domicilio_vendedor"] = _direccion(d, "vendedor")
        d["domicilio_comprador"] = _direccion(d, "comprador")
        precio, arras = monto(d.get("precio_total")), monto(d.get("monto_arras"))
        d["precio_total"], d["monto_arras"] = precio, arras
        d["monto_saldo"] = monto(d.get("monto_saldo")) or round((precio or 0) - (arras or 0), 2)
        d["pena_convencional"] = monto(d.get("pena_convencional")) or arras
        d["forma_pago_saldo"] = _txt(d.get("forma_pago_saldo")).lower() or "efectivo"
    d["clausulas_especiales"] = []
    return d


def nombre_archivo(tipo: str, datos: dict) -> str:
    quien = _txt(datos.get("nombre_arrendatario" if tipo == "arrendamiento" else "nombre_comprador"))
    quien = re.sub(r"[^A-Za-z0-9]+", "_", _sin_acentos(quien)).strip("_")[:40]
    base = "Contrato_Arrendamiento" if tipo == "arrendamiento" else "Promesa_Compraventa"
    return f"{base}_{quien}.pdf" if quien else f"{base}.pdf"


def _sin_acentos(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _capturados(datos: dict) -> str:
    vistos = []
    for k, v in datos.items():
        if k in ("clausulas_especiales",) or v in (None, "", False):
            continue
        vistos.append(f"{k}={v}")
    return "; ".join(vistos)


def resumen_borrador(borrador: dict | None) -> str:
    """Línea para el prompt del sistema: qué contrato está a medias y qué falta."""
    if not borrador or borrador.get("tipo") not in TIPOS:
        return ""
    tipo, datos = borrador["tipo"], borrador.get("datos") or {}
    estado = "YA SE GENERÓ Y SE MANDÓ (si pide correcciones, guarda el cambio y vuelve a generarlo)" \
        if borrador.get("generado") else "EN CURSO"
    falta = faltantes(tipo, datos)
    return (f"\nCONTRATO {estado}: {TIPOS[tipo]}. Datos ya capturados: {_capturados(datos) or 'ninguno'}. "
            + (f"Faltan: {', '.join(falta)}." if falta else "Ya están todos los datos obligatorios."))


# ── Generación del PDF ────────────────────────────────────────────────────
async def generar_pdf(tipo: str, datos: dict) -> bytes:
    """Mismo generar_contrato.py que el módulo de Contratos + mismo convertidor a PDF."""
    from contrato_pdf import docx_a_pdf

    ruta_json = ruta_docx = ""
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
            ruta_json = f.name
        ruta_docx = ruta_json.replace(".json", ".docx")
        r = await asyncio.to_thread(
            subprocess.run, ["python3", os.fspath(_RAIZ / "generar_contrato.py"), tipo, ruta_json, ruta_docx],
            capture_output=True, text=True, timeout=45)
        if r.returncode != 0 or not os.path.exists(ruta_docx):
            log.error("generar_contrato falló: %s", (r.stderr or "")[:400])
            raise RuntimeError("no se pudo armar el contrato")
        return await docx_a_pdf(ruta_docx, TIPOS[tipo])
    finally:
        for p in (ruta_json, ruta_docx):
            if p:
                try:
                    os.unlink(p)
                except OSError:
                    pass


DESCRIPCION_DATOS = (
    "Llaves posibles. Inmueble: calle_inmueble, num_ext_inmueble, num_int_inmueble, "
    "colonia_inmueble, cp_inmueble, municipio_inmueble, estado_inmueble. "
    "ARRENDAMIENTO: destino_uso, nombre_arrendador, sexo_arrendador (M/F), "
    "arrendador_mismo_domicilio (true si vive en el inmueble), calle_arrendador, "
    "num_ext_arrendador, colonia_arrendador, cp_arrendador, municipio_arrendador, "
    "estado_arrendador, nombre_arrendatario, sexo_arrendatario, nombre_obligado_solidario, "
    "sexo_os, calle_os, num_ext_os, colonia_os, cp_os, municipio_os, estado_os, "
    "calle_inm_os, num_ext_inm_os, colonia_inm_os, cp_inm_os, municipio_inm_os, "
    "estado_inm_os (inmueble que respalda al aval), fecha_inicio, fecha_fin, plazo_meses "
    "(si dijo 'por un año' en vez de fecha de término), fecha_contrato, renta_mensual, "
    "deposito_garantia, dia_pago, forma_pago, pena_dia_num, testigo_1, testigo_2. "
    "PROMESA: nombre_vendedor, sexo_vendedor, vendedor_mismo_domicilio, calle_vendedor, "
    "num_ext_vendedor, colonia_vendedor, cp_vendedor, municipio_vendedor, estado_vendedor, "
    "nombre_comprador, sexo_comprador, calle_comprador, num_ext_comprador, colonia_comprador, "
    "cp_comprador, municipio_comprador, estado_comprador, precio_total, monto_arras, "
    "monto_saldo, pena_convencional, forma_pago_saldo, banco_vendedor, cuenta_vendedor, "
    "fecha_contrato, fecha_limite_escritura, escritura_numero, notario_nombre, "
    "notario_numero, estado_notaria, tomo_registro, registro, testigo_1, testigo_2.")

# ── Herramientas para el modelo ───────────────────────────────────────────
CONTRATO_TOOLS = [
    {"name": "contrato_guardar_datos",
     "description": (
         "Guarda los datos de un contrato que el asesor te está dictando (arrendamiento o promesa de "
         "compraventa) en un borrador que no se pierde entre mensajes. Llámala CADA vez que el asesor "
         "te dé datos nuevos o te corrija alguno, con SOLO lo nuevo: lo anterior se conserva. Devuelve "
         "qué falta. Montos como número (15000), fechas como AAAA-MM-DD, nombres completos como los "
         "dijo. Para empezar un contrato distinto al que hay en curso manda nuevo=true."),
     "input_schema": {"type": "object", "properties": {
         "tipo": {"type": "string", "enum": ["arrendamiento", "promesa"]},
         "nuevo": {"type": "boolean", "description": "true para descartar el borrador anterior y empezar otro"},
         "datos": {"type": "object", "description": (
DESCRIPCION_DATOS),
             "additionalProperties": True}},
         "required": ["tipo", "datos"]}},
    {"name": "contrato_generar",
     "description": (
         "Arma el contrato del borrador en PDF listo para imprimir y se lo manda al asesor por este "
         "mismo WhatsApp. Úsala en cuanto contrato_guardar_datos diga que ya no falta nada (no "
         "pidas confirmación extra si el asesor ya pidió el contrato), o cuando el asesor pida "
         "volver a mandarlo tras una corrección. Si falta algo, te dice qué y NO se genera."),
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "contrato_cancelar",
     "description": "Descarta el borrador del contrato en curso cuando el asesor lo pida.",
     "input_schema": {"type": "object", "properties": {}}},
]
NOMBRES_CONTRATO_TOOLS = {t["name"] for t in CONTRATO_TOOLS}


def _limpiar_entrantes(datos: Any) -> dict:
    if not isinstance(datos, dict):
        return {}
    limpio = {}
    for k, v in datos.items():
        k = re.sub(r"[^a-z0-9_]", "", str(k).lower())[:40]
        if not k or v is None:
            continue
        if isinstance(v, (dict, list)):
            continue
        limpio[k] = v if isinstance(v, (bool, int, float)) else str(v).strip()[:300]
    return limpio


async def ejecutar_tool_contrato(name: str, args: dict, *, user_id: str, conversacion_id: str,
                                 numero: dict, wa_id: str, contacto_id: str, hoy: date,
                                 sb_get, sb_patch, enviar_pdf, guardar_mensaje, guardar_archivo,
                                 pais_de_usuario=None, tiene_acceso=None) -> str:
    """Ejecuta una herramienta de contrato. Nunca levanta: siempre devuelve texto para el modelo."""
    rows = await sb_get("wa2_conversaciones", {"id": f"eq.{conversacion_id}",
                                               "select": "asesor_ctx", "limit": "1"})
    ctx = (rows[0].get("asesor_ctx") or {}) if rows else {}
    borrador = ctx.get("contrato") or {}

    async def _guardar(nuevo_borrador: dict | None) -> None:
        if nuevo_borrador is None:
            ctx.pop("contrato", None)
        else:
            nuevo_borrador["actualizado"] = datetime.now(timezone.utc).isoformat()
            ctx["contrato"] = nuevo_borrador
        await sb_patch("wa2_conversaciones", {"id": f"eq.{conversacion_id}"}, {"asesor_ctx": ctx})

    if name == "contrato_cancelar":
        if not borrador:
            return "No había ningún contrato en curso."
        await _guardar(None)
        return "Listo, descarté el borrador del contrato."

    if name == "contrato_guardar_datos":
        tipo = _txt(args.get("tipo")).lower()
        if tipo not in TIPOS:
            return "Dime si es contrato de arrendamiento o promesa de compraventa."
        if args.get("nuevo") or borrador.get("tipo") not in (None, tipo):
            if borrador.get("tipo") and borrador.get("tipo") != tipo and not args.get("nuevo") \
                    and not borrador.get("generado"):
                return (f"Hay un {TIPOS[borrador['tipo']].lower()} a medias. Pregúntale al asesor si lo "
                        "descarto para empezar este; si dice que sí, vuelve a llamar con nuevo=true.")
            borrador = {}
        datos = dict(borrador.get("datos") or {})
        datos.update(_limpiar_entrantes(args.get("datos")))
        nuevo = {"tipo": tipo, "datos": datos}
        await _guardar(nuevo)
        falta = faltantes(tipo, datos)
        malos = problemas(tipo, datos)
        partes = [f"Guardado en el borrador de {TIPOS[tipo].lower()}."]
        if malos:
            partes.append("OJO, hay que corregir: " + "; ".join(malos) + ".")
        if falta:
            partes.append(f"Faltan {len(falta)} datos obligatorios, en este orden: " + "; ".join(falta)
                          + ". Pide los siguientes 2 o 3, no todos de golpe.")
        elif not malos:
            partes.append("Ya están TODOS los obligatorios: llama contrato_generar ahora. "
                          f"(Opcionales que el asesor puede agregar si quiere: {OPCIONALES[tipo]}.)")
        return " ".join(partes)

    if name == "contrato_generar":
        if not borrador or borrador.get("tipo") not in TIPOS:
            return "No hay ningún contrato en curso. Pregúntale qué contrato quiere y empieza a guardar datos."
        tipo, datos = borrador["tipo"], borrador.get("datos") or {}
        falta = faltantes(tipo, datos)
        if falta:
            return "Todavía no se puede generar. Faltan: " + "; ".join(falta) + "."
        malos = problemas(tipo, datos)
        if malos:
            return "No lo generé porque hay datos que no cuadran: " + "; ".join(malos) + "."
        if tiene_acceso is not None:
            try:
                if not await tiene_acceso(user_id):
                    return ("No lo generé: los contratos son parte del plan de pago y esta cuenta no lo "
                            "tiene activo. Que lo active en Broquer > Suscripción.")
            except Exception as e:
                log.warning("No se pudo revisar la suscripción: %s", e)
        pais = "MX"
        if pais_de_usuario is not None:
            try:
                pais = (await pais_de_usuario(user_id)) or "MX"
            except Exception:
                pais = "MX"
        listos = datos_para_generador(tipo, datos, hoy, pais)
        try:
            pdf = await generar_pdf(tipo, listos)
        except Exception as e:
            log.exception("Contrato por WhatsApp: no se pudo generar: %s", e)
            return ("No pude armar el PDF por un error del servidor. Dile que lo intente otra vez en un "
                    "momento o que lo saque desde Broquer > Contratos con los mismos datos.")
        archivo = nombre_archivo(tipo, datos)
        quien = _txt(datos.get("nombre_arrendatario" if tipo == "arrendamiento" else "nombre_comprador"))
        pie = f"{TIPOS[tipo]}{' · ' + quien if quien else ''} · listo para imprimir"
        wamid, error = await enviar_pdf(numero, wa_id, pdf, archivo, pie)
        if error or not wamid:
            detalle = (error or {}).get("message") or "WhatsApp no lo aceptó"
            return f"El PDF se armó pero no se pudo mandar por WhatsApp ({detalle[:120]}). Díselo tal cual."
        media_url = media_path = None
        try:
            media_url, media_path = await guardar_archivo(user_id, conversacion_id, pdf,
                                                          "application/pdf", archivo)
        except Exception as e:
            log.warning("No se guardó copia del contrato en la bandeja: %s", e)
        try:
            await guardar_mensaje(user_id, contacto_id, conversacion_id, wamid, "out", "ia",
                                  f"[documento] {archivo} {pie}", media_url, media_path)
        except Exception as e:
            log.warning("No se registró el contrato en la bandeja: %s", e)
        borrador["generado"] = True
        await _guardar(borrador)
        extra = ""
        if tipo == "arrendamiento":
            extra = (f" Vigencia del {fecha_hablada(listos['fecha_inicio'])} al "
                     f"{fecha_hablada(listos['fecha_fin'])}.")
        return (f"Listo: el PDF '{archivo}' ya le llegó por este WhatsApp, listo para imprimir.{extra} "
                "Confírmaselo en una línea; si quiere corregir algo, guarda el cambio y vuelve a generarlo.")

    return "No reconozco esa herramienta de contrato."


# ── El mismo contrato desde el asistente de la app (Cecilia en Cecil, Broq en Broquer) ──
async def contrato_para_asistente(user_id: str, tipo: str, datos: Any, hoy: date, *,
                                  pais_de_usuario=None, tiene_acceso=None) -> tuple[str, bytes | None, str]:
    """Revisa lo dictado y, si está completo, arma el PDF.

    Devuelve (texto para el modelo, pdf o None, nombre del archivo). Si falta
    algo NO genera: le dice al modelo qué preguntar, en orden, para que el
    asesor (a veces manejando) lo vaya dictando de 2 en 2.
    """
    tipo = _txt(tipo).lower()
    if tipo not in TIPOS:
        return "Pregúntale si es contrato de arrendamiento o promesa de compraventa.", None, ""
    datos = _limpiar_entrantes(datos)
    falta = faltantes(tipo, datos)
    if falta:
        return ("NO se generó todavía. Faltan estos datos obligatorios, en este orden: " + "; ".join(falta)
                + ". Pídele al asesor los siguientes 2 o 3 (no todos de golpe), en frases cortas; cuando "
                "te los dé, vuelve a llamar generar_contrato con TODOS los datos juntos (los de antes y "
                "los nuevos)."), None, ""
    malos = problemas(tipo, datos)
    if malos:
        return "NO se generó: hay datos que no cuadran: " + "; ".join(malos) + ". Pídele que los corrija.", None, ""
    if tiene_acceso is not None:
        try:
            if not await tiene_acceso(user_id):
                return ("NO se generó: los contratos son parte del plan de pago y esta cuenta no lo tiene "
                        "activo. Dile que lo active en Suscripción."), None, ""
        except Exception as e:
            log.warning("No se pudo revisar la suscripción: %s", e)
    pais = "MX"
    if pais_de_usuario is not None:
        try:
            pais = (await pais_de_usuario(user_id)) or "MX"
        except Exception:
            pais = "MX"
    listos = datos_para_generador(tipo, datos, hoy, pais)
    try:
        pdf = await generar_pdf(tipo, listos)
    except Exception as e:
        log.exception("Contrato del asistente: no se pudo generar: %s", e)
        return ("No se pudo armar el PDF por un error del servidor. Dile que lo intente de nuevo en un "
                "momento o que lo saque desde el módulo Contratos."), None, ""
    archivo = nombre_archivo(tipo, datos)
    extra = ""
    if tipo == "arrendamiento":
        extra = (f" Vigencia del {fecha_hablada(listos['fecha_inicio'])} al "
                 f"{fecha_hablada(listos['fecha_fin'])}.")
    return (f"Listo: el PDF '{archivo}' se generó y se está abriendo en la pantalla del asesor, listo "
            f"para imprimir.{extra} Confírmaselo en una frase corta; si quiere corregir algo, vuelve a "
            "llamar generar_contrato con el cambio."), pdf, archivo

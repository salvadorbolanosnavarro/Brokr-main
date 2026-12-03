"""Operaciones de ISR y de análisis comparativo de mercado (ACM)."""
from __future__ import annotations

from cecil_api import isr
from cecil_api.catalogo import FECHA, ID, booleano, entero, numero, operacion, opciones, texto
from cecil_api.errores import ErrorCecil
from cecil_api.util import fecha, solo, uuid_valido

# ═══════════════════════════════════════════════════════════════════════════
# ISR
# ═══════════════════════════════════════════════════════════════════════════


@operacion(nombre="isr_calcular", titulo="Calcular ISR de una venta",
           descripcion=("Calcula el ISR (federal y estatal) y, si aplica, el IVA por la venta de un inmueble en México, "
                        "con INPC y UDIS oficiales de Banxico: actualización de costo, depreciación, piso del 10%, "
                        "exención de casa habitación (700,000 UDIS), copropiedad, herencia/donación y viejos pesos. "
                        "Es el mismo cálculo de la calculadora de ISR de Cecil."),
           modulo="isr", accion="leer", metodo="POST", ruta="/isr/calcular",
           propiedades={
               "tipo": opciones("Qué se vende.", ["casa", "terreno", "comercial"], default="casa"),
               "precio_venta": numero("Precio de venta (MXN)."),
               "costo_adquisicion": numero("Lo que pagó el vendedor al adquirir (MXN). En herencia/donación, lo que pagó quien lo COMPRÓ."),
               "mes_adquisicion": entero("Mes de adquisición (1-12).", minimum=1, maximum=12),
               "anio_adquisicion": entero("Año de adquisición.", minimum=1950, maximum=2030),
               "fecha_venta": texto(f"Fecha de firma de la escritura ({FECHA})."),
               "forma_adquisicion": opciones("Cómo lo adquirió el vendedor.", ["compra", "herencia", "donacion"], default="compra"),
               "porcentaje_copropiedad": entero("Si hay copropiedad, el % del vendedor (1-99).", minimum=1, maximum=99),
               "mejoras": numero("Mejoras con factura (MXN, IVA incluido)."),
               "gastos_escrituracion": numero("Gastos de escrituración al adquirir (MXN)."),
               "comision": numero("Comisión de esta venta con factura (MXN, IVA incluido)."),
               "exencion_casa": opciones("Casa habitación: 'aplica' si vive ahí y no usó la exención en 3 años; 'ya_usada'; 'no_se' (calcula sin exención).",
                                         ["no_se", "aplica", "ya_usada"], default="no_se"),
               "pct_terreno": entero("% del valor que es terreno (boleta predial). Por defecto 20.", minimum=0, maximum=100),
               "viejos_pesos": booleano("Adquisiciones antes de 1993: true si el costo está en viejos pesos como dice la escritura.", default=True),
           },
           requeridos=("precio_venta", "costo_adquisicion", "mes_adquisicion", "anio_adquisicion", "fecha_venta"),
           zapier=({"tipo": "accion", "clave": "calcular_isr", "etiqueta": "Calcular ISR de una venta",
                    "descripcion": "Calcula el ISR de la venta de un inmueble con valores oficiales de Banxico."},))
async def isr_calcular(c, a):
    a = dict(a)
    a["fecha_venta"] = fecha(a["fecha_venta"], "fecha_venta")

    async def inpc(anio: int, mes: int) -> dict:
        return await c.interno("GET", f"/api/inpc/{int(anio)}/{int(mes)}")

    async def udis(fecha_iso: str) -> float:
        return (await c.interno("GET", f"/api/udis/{fecha_iso}"))["valor"]

    try:
        resultado = await isr.calcular(a, inpc, udis)
    except isr.ErrorISR as e:
        raise ErrorCecil(400, str(e))
    return isr.resumen(resultado)


# ═══════════════════════════════════════════════════════════════════════════
# ACM — análisis comparativo de mercado
# ═══════════════════════════════════════════════════════════════════════════


@operacion(nombre="acm_listar", titulo="Análisis comparativos",
           descripcion="Lista de análisis comparativos de mercado (ACM) con su valor estimado, confianza, precio de salida y cuántas veces lo vio el propietario. Un admin de empresa ve los de todo el equipo.",
           modulo="acm", accion="leer", metodo="GET", ruta="/acm",
           propiedades={"propiedad_id": texto("Solo los de este inmueble."), "contacto_id": texto("Solo los de este contacto.")},
           zapier=({"tipo": "trigger", "clave": "acm_nuevo", "etiqueta": "Nuevo análisis comparativo",
                    "descripcion": "Se dispara cuando se crea un ACM.", "lista": "acm", "args": {}},))
async def acm_listar(c, a):
    filas = await c.interno("GET", "/acm", params=solo(a, {"propiedad_id", "contacto_id"}))
    return {"acm": filas if isinstance(filas, list) else []}


@operacion(nombre="acm_ver", titulo="Ver análisis comparativo",
           descripcion="ACM completo: inmueble sujeto, comparables (con precio, m², distancia y ajustes), resultado (valor, rango, confianza) y estrategia de precio.",
           modulo="acm", accion="leer", metodo="GET", ruta="/acm/{id}",
           propiedades={"id": ID}, requeridos=("id",))
async def acm_ver(c, a):
    return await c.interno("GET", f"/acm/{uuid_valido(a['id'])}")


@operacion(nombre="acm_crear", titulo="Crear análisis comparativo",
           descripcion="Arma un ACM para un inmueble con los comparables que ya hay en la base de la zona. Si faltan comparables, la respuesta lo indica (faltan_comparables) y puedes llamar acm_investigar.",
           modulo="acm", accion="escribir", metodo="POST", ruta="/acm",
           propiedades={
               "tipo": texto("Tipo: casa, departamento, terreno, local, oficina…", default="casa"),
               "operacion": opciones("Operación.", ["venta", "renta"], default="venta"),
               "colonia": texto("Colonia."), "ciudad": texto("Ciudad."), "estado": texto("Estado."),
               "direccion": texto("Dirección (opcional)."),
               "lat": numero("Latitud (opcional)."), "lng": numero("Longitud (opcional)."),
               "m2_construccion": numero("m² de construcción."), "m2_terreno": numero("m² de terreno."),
               "recamaras": entero("Recámaras."), "banos": numero("Baños."), "estacionamientos": entero("Estacionamientos."),
               "antiguedad": entero("Antigüedad en años."),
               "conservacion": opciones("Estado de conservación.", ["excelente", "bueno", "regular", "remodelar"], default="bueno"),
               "ajuste_general_pct": numero("Ajuste general en % (-30 a 30)."),
               "precio_esperado": numero("Precio que el propietario quiere pedir."),
               "propiedad_id": texto("Inmueble de Cecil ligado."), "contacto_id": texto("Propietario (contacto) ligado."),
           },
           requeridos=("colonia", "ciudad"),
           zapier=({"tipo": "accion", "clave": "crear_acm", "etiqueta": "Crear análisis comparativo",
                    "descripcion": "Arma un ACM de un inmueble con comparables de la zona."},))
async def acm_crear(c, a):
    sujeto = {k: v for k, v in a.items() if v is not None}
    return await c.interno("POST", "/acm", json={"sujeto": sujeto})


@operacion(nombre="acm_investigar", titulo="Buscar más comparables",
           descripcion="Busca comparables nuevos en portales para un ACM al que le faltan. Tarda y consume créditos de búsqueda.",
           modulo="acm", accion="escribir", metodo="POST", ruta="/acm/{id}/investigar",
           propiedades={"id": ID}, requeridos=("id",), externa=True)
async def acm_investigar(c, a):
    return await c.interno("POST", f"/acm/{uuid_valido(a['id'])}/investigar")


@operacion(nombre="acm_liga", titulo="Liga para el propietario",
           descripcion="Activa (o desactiva) la liga pública del ACM para mandársela al propietario. Regresa la URL.",
           modulo="acm", accion="escribir", metodo="POST", ruta="/acm/{id}/liga",
           propiedades={"id": ID, "activa": booleano("true = activar; false = desactivar.", default=True)},
           requeridos=("id",))
async def acm_liga(c, a):
    return await c.interno("POST", f"/acm/{uuid_valido(a['id'])}/liga", json={"activa": a["activa"]})

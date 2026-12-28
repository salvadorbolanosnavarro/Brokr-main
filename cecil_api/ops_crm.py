"""Operaciones de cuenta, equipo, inmuebles, contactos, tareas y notas.

Todas leen y escriben como el usuario (RLS), así que una cuenta de agente en
una empresa ve exactamente lo que ve en Cecil: sus registros, los que le
asignaron y, si su rol lo permite, los del equipo.
"""
from __future__ import annotations

from typing import Any

from cecil_api.catalogo import (DESPLAZAMIENTO, FECHA, ID, LIMITE, booleano, entero, lista, numero,
                                operacion, opciones, texto)
from cecil_api.errores import ErrorCecil
from cecil_api.util import (ahora_iso, busqueda, fecha_hora_local, id_texto, momento, pagina, solo,
                            uuid_valido)

# ═══════════════════════════════════════════════════════════════════════════
# PERFIL Y EQUIPO
# ═══════════════════════════════════════════════════════════════════════════

_CAMPOS_PERFIL = "id,email,nombre,telefono,plan,rol,pais,slug,nombre_publico,foto_url,zona_cobertura,created_at"


@operacion(nombre="mi_cuenta", titulo="Mi cuenta",
           descripcion="Datos de la cuenta dueña de la llave: nombre, correo, plan, país, empresa, rol en la empresa y permisos. Úsala primero para saber quién eres y qué puedes ver.",
           modulo="perfil", accion="leer", metodo="GET", ruta="/yo")
async def mi_cuenta(c, a):
    filas = await c.leer("usuarios", {"id": f"eq.{c.user_id}", "select": _CAMPOS_PERFIL, "limit": "1"})
    try:
        empresa = await c.interno("GET", "/org")
    except ErrorCecil:
        empresa = None
    return {"cuenta": filas[0] if filas else {"id": c.user_id}, "empresa": empresa}


@operacion(nombre="equipo_listar", titulo="Miembros del equipo",
           descripcion="Lista a los miembros de tu empresa con su rol, permisos y si están activos. Sirve para traducir ids de agentes (user_id, asignado_a) a nombres.",
           modulo="equipo", accion="leer", metodo="GET", ruta="/equipo")
async def equipo_listar(c, a):
    return await c.interno("GET", "/org/miembros")


# ═══════════════════════════════════════════════════════════════════════════
# PROPIEDADES
# ═══════════════════════════════════════════════════════════════════════════

_LISTA_PROPIEDAD = ("id,titulo,clave_interna,tipo,subtipo,operacion,precio,precio_renta,moneda,estatus,"
                    "calle,num_exterior,colonia,ciudad,estado,cp,recamaras,banos,medio_bano,estacionamientos,"
                    "m2_construccion,m2_terreno,archivada,en_bolsa,exclusiva,eb_public_id,user_id,asignado_a,org_id,"
                    "fotos,created_at,updated_at,publicada_en")

_CAMPOS_PROPIEDAD = {
    "titulo": texto("Título del anuncio."),
    "descripcion": texto("Descripción pública."),
    "descripcion_privada": texto("Notas privadas que no se publican."),
    "tipo": texto("Tipo: casa, departamento, terreno, local, oficina, bodega…"),
    "subtipo": texto("Subtipo (opcional)."),
    "operacion": opciones("Operación.", ["venta", "renta", "venta_renta"]),
    "precio": numero("Precio de venta."),
    "precio_renta": numero("Precio de renta mensual."),
    "moneda": opciones("Moneda.", ["MXN", "USD"]),
    "estatus": texto("Estatus: disponible, apartada, vendida, rentada…"),
    "m2_construccion": numero("Metros cuadrados de construcción."),
    "m2_terreno": numero("Metros cuadrados de terreno."),
    "recamaras": entero("Recámaras."),
    "banos": numero("Baños completos."),
    "medio_bano": entero("Medios baños."),
    "estacionamientos": entero("Lugares de estacionamiento."),
    "niveles": entero("Niveles."),
    "antiguedad": entero("Antigüedad en años."),
    "mantenimiento": numero("Cuota de mantenimiento mensual."),
    "calle": texto("Calle."),
    "num_exterior": texto("Número exterior."),
    "num_interior": texto("Número interior."),
    "colonia": texto("Colonia."),
    "ciudad": texto("Ciudad o municipio."),
    "estado": texto("Estado."),
    "cp": texto("Código postal."),
    "pais": texto("País (código de 2 letras, p. ej. MX)."),
    "latitud": numero("Latitud."),
    "longitud": numero("Longitud."),
    "amenidades": lista("Amenidades."),
    "etiquetas": lista("Etiquetas internas."),
    "notas": texto("Notas internas."),
    "clave_interna": texto("Clave interna del inmueble."),
    "exclusiva": texto("Exclusiva: si, no…"),
    "comision_venta_pct": numero("Comisión de venta en %."),
    "comision_renta_meses": numero("Comisión de renta en meses."),
}
_ESCRIBIBLES_PROPIEDAD = set(_CAMPOS_PROPIEDAD) | {"archivada"}


def _resumen_propiedad(p: dict) -> dict:
    fotos = p.pop("fotos", None) or []
    p["foto_principal"] = fotos[0] if fotos else None
    p["total_fotos"] = len(fotos)
    return p


@operacion(nombre="propiedades_buscar", titulo="Buscar inmuebles",
           descripcion="Busca en el inventario de inmuebles que puedes ver (los tuyos, los asignados y, si tu rol lo permite, los de tu empresa). Filtra por texto, operación, tipo, precio, recámaras y ubicación.",
           modulo="propiedades", accion="leer", metodo="GET", ruta="/propiedades",
           propiedades={
               "q": texto("Texto libre: título, colonia, calle, ciudad o clave."),
               "operacion": opciones("Operación.", ["venta", "renta"]),
               "tipo": texto("Tipo de inmueble (casa, departamento…)."),
               "estatus": texto("Estatus exacto (disponible, vendida…)."),
               "ciudad": texto("Ciudad."),
               "colonia": texto("Colonia."),
               "precio_min": numero("Precio mínimo."),
               "precio_max": numero("Precio máximo."),
               "recamaras_min": entero("Recámaras mínimas."),
               "archivadas": booleano("true = solo archivadas; false (por defecto) = solo activas.", default=False),
               "asignado_a": texto("Solo los asignados a este agente (user id)."),
               "creadas_desde": texto("Solo creadas desde esta fecha (AAAA-MM-DD o ISO)."),
               "actualizadas_desde": texto("Solo modificadas desde esta fecha (AAAA-MM-DD o ISO)."),
               "orden": opciones("Orden.", ["recientes", "actualizadas", "precio_asc", "precio_desc"], default="recientes"),
               "limite": LIMITE, "desplazamiento": DESPLAZAMIENTO,
           },
           zapier=({"tipo": "trigger", "clave": "propiedad_nueva", "etiqueta": "Nuevo inmueble",
                    "descripcion": "Se dispara cuando se da de alta un inmueble.", "lista": "propiedades",
                    "args": {"orden": "recientes", "limite": 50}},
                   {"tipo": "trigger", "clave": "propiedad_actualizada", "etiqueta": "Inmueble actualizado",
                    "descripcion": "Se dispara cuando cambia un inmueble (precio, estatus, datos).", "lista": "propiedades",
                    "args": {"orden": "actualizadas", "limite": 50}, "id_compuesto": "updated_at"},
                   {"tipo": "busqueda", "clave": "buscar_propiedad", "etiqueta": "Buscar inmueble",
                    "descripcion": "Encuentra un inmueble por texto o clave.", "lista": "propiedades",
                    "campos": ["q", "operacion", "tipo"]}))
async def propiedades_buscar(c, a):
    params: dict[str, Any] = {"select": _LISTA_PROPIEDAD, "limit": a["limite"], "offset": a["desplazamiento"],
                              "archivada": "is.true" if a["archivadas"] else "not.is.true"}
    if a.get("q"):
        q = busqueda(a["q"])
        if q:
            params["or"] = (f"(titulo.ilike.*{q}*,colonia.ilike.*{q}*,calle.ilike.*{q}*,ciudad.ilike.*{q}*,"
                            f"clave_interna.ilike.*{q}*,eb_public_id.ilike.*{q}*)")
    if a.get("operacion"):
        params["operacion"] = f"ilike.*{a['operacion']}*"
    for campo in ("tipo", "ciudad", "colonia"):
        if a.get(campo):
            params[campo] = f"ilike.*{busqueda(a[campo])}*"
    if a.get("estatus"):
        params["estatus"] = f"eq.{busqueda(a['estatus'])}"
    rango = []
    if a.get("precio_min") is not None:
        rango.append(f"precio.gte.{a['precio_min']}")
    if a.get("precio_max") is not None:
        rango.append(f"precio.lte.{a['precio_max']}")
    if a.get("recamaras_min") is not None:
        rango.append(f"recamaras.gte.{a['recamaras_min']}")
    if a.get("creadas_desde"):
        rango.append(f"created_at.gte.{momento(a['creadas_desde'], 'creadas_desde')}")
    if a.get("actualizadas_desde"):
        rango.append(f"updated_at.gte.{momento(a['actualizadas_desde'], 'actualizadas_desde')}")
    if rango:
        params["and"] = "(" + ",".join(rango) + ")"
    if a.get("asignado_a"):
        params["asignado_a"] = f"eq.{uuid_valido(a['asignado_a'], 'asignado_a')}"
    params["order"] = {"recientes": "created_at.desc", "actualizadas": "updated_at.desc.nullslast",
                       "precio_asc": "precio.asc.nullslast", "precio_desc": "precio.desc.nullslast"}[a["orden"]]
    filas = [_resumen_propiedad(p) for p in await c.leer("propiedades", params)]
    return {"propiedades": filas, **pagina(filas, a["limite"], a["desplazamiento"])}


@operacion(nombre="propiedad_ver", titulo="Ver inmueble",
           descripcion="Todos los datos de un inmueble: ficha completa, fotos, comisiones, interesados ligados y notas recientes del historial.",
           modulo="propiedades", accion="leer", metodo="GET", ruta="/propiedades/{id}",
           propiedades={"id": ID}, requeridos=("id",))
async def propiedad_ver(c, a):
    pid = uuid_valido(a["id"])
    filas = await c.leer("propiedades", {"id": f"eq.{pid}", "select": "*", "limit": "1"})
    if not filas:
        raise ErrorCecil(404, "Ese inmueble no existe o no tienes permiso para verlo.")
    p = filas[0]
    ligas = await c.leer("contactos_propiedades", {"propiedad_id": f"eq.{pid}", "select": "contacto_id,relacion,created_at", "limit": "200"})
    contactos: dict[str, dict] = {}
    ids = sorted({l["contacto_id"] for l in ligas if l.get("contacto_id")})
    if ids:
        lista_ids = ",".join(f'"{i}"' for i in ids[:200])
        for ct in await c.leer("contactos", {"id": f"in.({lista_ids})", "select": "id,nombre,apellido,telefono,email,estatus"}):
            contactos[ct["id"]] = ct
    p["interesados"] = [{**l, "contacto": contactos.get(l["contacto_id"])} for l in ligas]
    p["notas_recientes"] = await c.leer("actividades", {"propiedad_id": f"eq.{pid}", "order": "created_at.desc", "limit": "20",
                                                        "select": "id,tipo,categoria,texto,user_id,created_at"})
    return p


@operacion(nombre="propiedad_crear", titulo="Crear inmueble",
           descripcion="Da de alta un inmueble en tu inventario (queda en tu empresa si perteneces a una).",
           modulo="propiedades", accion="escribir", metodo="POST", ruta="/propiedades",
           propiedades=_CAMPOS_PROPIEDAD, requeridos=("titulo",),
           zapier=({"tipo": "accion", "clave": "crear_propiedad", "etiqueta": "Crear inmueble",
                    "descripcion": "Da de alta un inmueble en Cecil."},))
async def propiedad_crear(c, a):
    fila = solo(a, _ESCRIBIBLES_PROPIEDAD)
    ahora = ahora_iso()
    fila.update({"user_id": c.user_id, "org_id": await c.org_id(), "created_at": ahora, "updated_at": ahora})
    creada = await c.rest("POST", "propiedades", json=fila, prefer="return=representation")
    if not creada:
        raise ErrorCecil(403, "No tienes permiso para crear inmuebles.")
    return _resumen_propiedad({k: v for k, v in creada[0].items()})


@operacion(nombre="propiedad_actualizar", titulo="Actualizar inmueble",
           descripcion="Cambia datos de un inmueble: precio, estatus, descripción, ubicación, archivarlo, etc. Solo se cambian los campos que mandes.",
           modulo="propiedades", accion="escribir", metodo="PATCH", ruta="/propiedades/{id}",
           propiedades={"id": ID, **_CAMPOS_PROPIEDAD, "archivada": booleano("true para archivar, false para reactivar.")},
           requeridos=("id",),
           zapier=({"tipo": "accion", "clave": "actualizar_propiedad", "etiqueta": "Actualizar inmueble",
                    "descripcion": "Cambia datos de un inmueble existente."},))
async def propiedad_actualizar(c, a):
    pid = uuid_valido(a["id"])
    cambios = solo(a, _ESCRIBIBLES_PROPIEDAD)
    if not cambios:
        raise ErrorCecil(400, "No mandaste nada que cambiar.")
    cambios["updated_at"] = ahora_iso()
    filas = await c.rest("PATCH", "propiedades", params={"id": f"eq.{pid}"}, json=cambios, prefer="return=representation")
    if not filas:
        raise ErrorCecil(404, "Ese inmueble no existe o no tienes permiso para editarlo.")
    return _resumen_propiedad(filas[0])


# ═══════════════════════════════════════════════════════════════════════════
# CONTACTOS / CRM
# ═══════════════════════════════════════════════════════════════════════════

_LISTA_CONTACTO = ("id,nombre,apellido,telefono,wa,email,empresa,puesto,tipo,fuente,estatus,probabilidad,etiquetas,"
                   "es_potencial,user_id,asignado_a,org_id,created_at,updated_at,fecha_cambio_estatus")

_CAMPOS_CONTACTO = {
    "nombre": texto("Nombre."),
    "apellido": texto("Apellido."),
    "telefono": texto("Teléfono (con lada)."),
    "email": texto("Correo electrónico."),
    "empresa": texto("Empresa."),
    "puesto": texto("Puesto."),
    "tipo": texto("Tipo: prospecto, cliente, propietario, comprador, arrendatario…"),
    "fuente": texto("Fuente del lead: Facebook, portal, referido…"),
    "estatus": texto("Etapa del embudo (clave de etapa, p. ej. nuevo, contactado, cita, negociacion, cerrado)."),
    "notas": texto("Notas."),
    "etiquetas": lista("Etiquetas."),
    "es_potencial": booleano("Marcar como prospecto potencial."),
}


@operacion(nombre="contactos_buscar", titulo="Buscar contactos",
           descripcion="Busca contactos/leads del CRM que puedes ver. Filtra por texto (nombre, teléfono, correo), etapa, fuente, tipo, etiqueta, agente asignado y fechas.",
           modulo="contactos", accion="leer", metodo="GET", ruta="/contactos",
           propiedades={
               "q": texto("Nombre, apellido, teléfono, correo o empresa."),
               "estatus": texto("Etapa del embudo."),
               "fuente": texto("Fuente."),
               "tipo": texto("Tipo de contacto."),
               "etiqueta": texto("Etiqueta."),
               "potencial": booleano("Solo prospectos potenciales."),
               "asignado_a": texto("Solo los asignados a este agente (user id)."),
               "creados_desde": texto("Creados desde (AAAA-MM-DD o ISO)."),
               "actualizados_desde": texto("Modificados desde (AAAA-MM-DD o ISO)."),
               "orden": opciones("Orden.", ["recientes", "actualizados", "nombre"], default="recientes"),
               "limite": LIMITE, "desplazamiento": DESPLAZAMIENTO,
           },
           zapier=({"tipo": "trigger", "clave": "contacto_nuevo", "etiqueta": "Nuevo contacto o lead",
                    "descripcion": "Se dispara cuando entra un contacto o lead nuevo al CRM.", "lista": "contactos",
                    "args": {"orden": "recientes", "limite": 50}},
                   {"tipo": "trigger", "clave": "contacto_actualizado", "etiqueta": "Contacto actualizado",
                    "descripcion": "Se dispara cuando cambia un contacto (etapa, datos, notas).", "lista": "contactos",
                    "args": {"orden": "actualizados", "limite": 50}, "id_compuesto": "updated_at"},
                   {"tipo": "busqueda", "clave": "buscar_contacto", "etiqueta": "Buscar contacto",
                    "descripcion": "Encuentra un contacto por nombre, teléfono o correo.", "lista": "contactos",
                    "campos": ["q"]}))
async def contactos_buscar(c, a):
    params: dict[str, Any] = {"select": _LISTA_CONTACTO, "limit": a["limite"], "offset": a["desplazamiento"]}
    if a.get("q"):
        q = busqueda(a["q"])
        digitos = "".join(ch for ch in q if ch.isdigit())
        filtros = [f"nombre.ilike.*{q}*", f"apellido.ilike.*{q}*", f"email.ilike.*{q}*", f"empresa.ilike.*{q}*", f"telefono.ilike.*{q}*"]
        if len(digitos) >= 6:
            filtros += [f"tel_norm.ilike.*{digitos[-10:]}*", f"wa_norm.ilike.*{digitos[-10:]}*"]
        params["or"] = "(" + ",".join(filtros) + ")"
    for campo in ("estatus", "fuente", "tipo"):
        if a.get(campo):
            params[campo] = f"ilike.{busqueda(a[campo])}"
    if a.get("etiqueta"):
        params["etiquetas"] = "cs.{" + busqueda(a["etiqueta"]) + "}"
    if a.get("potencial") is not None:
        params["es_potencial"] = "is.true" if a["potencial"] else "not.is.true"
    if a.get("asignado_a"):
        params["asignado_a"] = f"eq.{uuid_valido(a['asignado_a'], 'asignado_a')}"
    rango = []
    if a.get("creados_desde"):
        rango.append(f"created_at.gte.{momento(a['creados_desde'], 'creados_desde')}")
    if a.get("actualizados_desde"):
        rango.append(f"updated_at.gte.{momento(a['actualizados_desde'], 'actualizados_desde')}")
    if rango:
        params["and"] = "(" + ",".join(rango) + ")"
    params["order"] = {"recientes": "created_at.desc", "actualizados": "updated_at.desc.nullslast", "nombre": "nombre.asc"}[a["orden"]]
    filas = await c.leer("contactos", params)
    return {"contactos": filas, **pagina(filas, a["limite"], a["desplazamiento"])}


@operacion(nombre="contacto_ver", titulo="Ver contacto",
           descripcion="Ficha completa de un contacto: datos, etapa, inmuebles de interés, tareas y notas recientes del historial.",
           modulo="contactos", accion="leer", metodo="GET", ruta="/contactos/{id}",
           propiedades={"id": ID}, requeridos=("id",))
async def contacto_ver(c, a):
    cid = id_texto(a["id"])
    filas = await c.leer("contactos", {"id": f"eq.{cid}", "select": "*", "limit": "1"})
    if not filas:
        raise ErrorCecil(404, "Ese contacto no existe o no tienes permiso para verlo.")
    ct = filas[0]
    ligas = await c.leer("contactos_propiedades", {"contacto_id": f"eq.{cid}", "select": "propiedad_id,relacion,created_at", "limit": "200"})
    props: dict[str, dict] = {}
    ids = sorted({l["propiedad_id"] for l in ligas if l.get("propiedad_id")})
    if ids:
        for p in await c.leer("propiedades", {"id": f"in.({','.join(ids[:200])})", "select": "id,titulo,operacion,precio,moneda,colonia,ciudad,estatus"}):
            props[p["id"]] = p
    ct["inmuebles"] = [{**l, "inmueble": props.get(l["propiedad_id"])} for l in ligas]
    vinculos = await c.leer("tareas_contactos", {"contacto_id": f"eq.{cid}", "select": "tarea_id", "limit": "200"})
    tarea_ids = sorted({v["tarea_id"] for v in vinculos if v.get("tarea_id")})
    filtro = f"(contacto_id.eq.{cid}" + (f",id.in.({','.join(tarea_ids)})" if tarea_ids else "") + ")"
    ct["tareas"] = await c.leer("tareas", {"or": filtro, "order": "created_at.desc", "limit": "50",
                                            "select": "id,titulo,fecha_entrega,completada,asignado_a,user_id"})
    ct["notas_recientes"] = await c.leer("actividades", {"contacto_id": f"eq.{cid}", "order": "created_at.desc", "limit": "20",
                                                         "select": "id,tipo,categoria,texto,user_id,created_at"})
    return ct


@operacion(nombre="contacto_crear", titulo="Crear contacto",
           descripcion="Agrega un contacto o lead al CRM (queda en tu empresa si perteneces a una).",
           modulo="contactos", accion="escribir", metodo="POST", ruta="/contactos",
           propiedades=_CAMPOS_CONTACTO, requeridos=("nombre",),
           zapier=({"tipo": "accion", "clave": "crear_contacto", "etiqueta": "Crear contacto o lead",
                    "descripcion": "Agrega un contacto o lead al CRM de Cecil."},))
async def contacto_crear(c, a):
    fila = solo(a, set(_CAMPOS_CONTACTO))
    if fila.get("telefono"):
        fila["telefono"] = "".join(ch for ch in fila["telefono"] if ch.isdigit() or ch == "+")[:20]
    fila.setdefault("tipo", "prospecto")
    ahora = ahora_iso()
    fila.update({"user_id": c.user_id, "org_id": await c.org_id(), "created_at": ahora, "updated_at": ahora})
    creada = await c.rest("POST", "contactos", json=fila, prefer="return=representation")
    if not creada:
        raise ErrorCecil(403, "No tienes permiso para crear contactos.")
    return creada[0]


@operacion(nombre="contacto_actualizar", titulo="Actualizar contacto",
           descripcion="Cambia datos de un contacto. Solo se cambian los campos que mandes. Respeta los permisos de tu empresa (un agente puede editar los contactos que le asignaron).",
           modulo="contactos", accion="escribir", metodo="PATCH", ruta="/contactos/{id}",
           propiedades={"id": ID, **_CAMPOS_CONTACTO,
                        "probabilidad": opciones("Probabilidad de cierre.", ["baja", "media", "alta"])},
           requeridos=("id",),
           zapier=({"tipo": "accion", "clave": "actualizar_contacto", "etiqueta": "Actualizar contacto",
                    "descripcion": "Cambia datos o etapa de un contacto existente."},))
async def contacto_actualizar(c, a):
    cid = id_texto(a["id"])
    cambios = solo(a, set(_CAMPOS_CONTACTO) | {"probabilidad"})
    if not cambios:
        raise ErrorCecil(400, "No mandaste nada que cambiar.")
    await c.interno("PATCH", f"/org/contactos/{cid}", json=cambios)
    filas = await c.leer("contactos", {"id": f"eq.{cid}", "select": _LISTA_CONTACTO, "limit": "1"})
    return filas[0] if filas else {"ok": True, "id": cid}


@operacion(nombre="contacto_cambiar_etapa", titulo="Mover contacto de etapa",
           descripcion="Mueve un contacto a otra etapa del embudo y/o cambia su probabilidad de cierre. Consulta las etapas válidas con crm_catalogos.",
           modulo="contactos", accion="escribir", metodo="POST", ruta="/contactos/{id}/etapa",
           propiedades={"id": ID, "estatus": texto("Clave de la etapa nueva."),
                        "probabilidad": opciones("Probabilidad de cierre.", ["baja", "media", "alta"])},
           requeridos=("id",),
           zapier=({"tipo": "accion", "clave": "mover_etapa", "etiqueta": "Mover contacto de etapa",
                    "descripcion": "Cambia la etapa del embudo de un contacto."},))
async def contacto_cambiar_etapa(c, a):
    cid = id_texto(a["id"])
    cuerpo = solo(a, {"estatus", "probabilidad"})
    if not cuerpo:
        raise ErrorCecil(400, "Manda estatus y/o probabilidad.")
    return await c.interno("PATCH", f"/org/contactos/{cid}/etapa", json=cuerpo)


@operacion(nombre="contacto_ligar_inmueble", titulo="Ligar contacto con inmueble",
           descripcion="Registra que un contacto está interesado en un inmueble (o que es su propietario).",
           modulo="contactos", accion="escribir", metodo="POST", ruta="/contactos/{id}/inmuebles",
           propiedades={"id": ID, "propiedad_id": texto("Id del inmueble."),
                        "relacion": opciones("Relación.", ["interes", "propietario"], default="interes")},
           requeridos=("id", "propiedad_id"))
async def contacto_ligar_inmueble(c, a):
    fila = {"user_id": c.user_id, "contacto_id": id_texto(a["id"]), "propiedad_id": uuid_valido(a["propiedad_id"], "propiedad_id"),
            "relacion": a["relacion"], "org_id": await c.org_id()}
    creada = await c.rest("POST", "contactos_propiedades", json=fila, prefer="return=representation")
    return creada[0] if creada else {"ok": True}


@operacion(nombre="crm_catalogos", titulo="Etapas, tipos y fuentes del CRM",
           descripcion="Catálogos del CRM de tu cuenta o empresa: etapas del embudo (en orden), tipos de contacto y fuentes de leads.",
           modulo="contactos", accion="leer", metodo="GET", ruta="/crm/catalogos")
async def crm_catalogos(c, a):
    return await c.interno("GET", "/crm/catalogos")


# ═══════════════════════════════════════════════════════════════════════════
# TAREAS
# ═══════════════════════════════════════════════════════════════════════════

_LISTA_TAREA = ("id,titulo,descripcion,categoria,fecha_entrega,completada,fecha_completada,contacto_id,propiedad_id,"
                "user_id,asignado_a,org_id,notas,recordatorio_minutos_antes,created_at,updated_at")


@operacion(nombre="tareas_listar", titulo="Listar tareas",
           descripcion="Tareas y citas que puedes ver. Por defecto, las pendientes ordenadas por fecha de entrega. 'vencidas' = pendientes con fecha pasada.",
           modulo="tareas", accion="leer", metodo="GET", ruta="/tareas",
           propiedades={
               "estado": opciones("Qué tareas.", ["pendientes", "vencidas", "completadas", "todas"], default="pendientes"),
               "desde": texto(f"Fecha de entrega desde ({FECHA} u ISO)."),
               "hasta": texto(f"Fecha de entrega hasta ({FECHA} u ISO)."),
               "q": texto("Texto en título o notas."),
               "asignado_a": texto("Solo las asignadas a este agente (user id)."),
               "contacto_id": texto("Solo las de este contacto."),
               "propiedad_id": texto("Solo las de este inmueble."),
               "orden": opciones("Orden.", ["entrega", "recientes", "actualizadas"], default="entrega"),
               "limite": LIMITE, "desplazamiento": DESPLAZAMIENTO,
           },
           zapier=({"tipo": "trigger", "clave": "tarea_nueva", "etiqueta": "Nueva tarea",
                    "descripcion": "Se dispara cuando se crea una tarea o cita.", "lista": "tareas",
                    "args": {"estado": "todas", "orden": "recientes", "limite": 50}},
                   {"tipo": "trigger", "clave": "tarea_completada", "etiqueta": "Tarea completada",
                    "descripcion": "Se dispara cuando se completa una tarea.", "lista": "tareas",
                    "args": {"estado": "completadas", "orden": "actualizadas", "limite": 50}, "id_compuesto": "fecha_completada"},
                   {"tipo": "trigger", "clave": "tarea_vencida", "etiqueta": "Tarea vencida",
                    "descripcion": "Se dispara cuando una tarea pendiente pasa su fecha de entrega.", "lista": "tareas",
                    "args": {"estado": "vencidas", "orden": "entrega", "limite": 50}}))
async def tareas_listar(c, a):
    params: dict[str, Any] = {"select": _LISTA_TAREA, "limit": a["limite"], "offset": a["desplazamiento"]}
    rango = []
    estado = a["estado"]
    if estado in ("pendientes", "vencidas"):
        params["completada"] = "not.is.true"
    elif estado == "completadas":
        params["completada"] = "is.true"
    if estado == "vencidas":
        rango.append(f"fecha_entrega.lt.{ahora_iso()}")
    if a.get("desde"):
        rango.append(f"fecha_entrega.gte.{momento(a['desde'], 'desde')}")
    if a.get("hasta"):
        rango.append(f"fecha_entrega.lte.{momento(a['hasta'], 'hasta', fin=True)}")
    if rango:
        params["and"] = "(" + ",".join(rango) + ")"
    if a.get("q"):
        q = busqueda(a["q"])
        params["or"] = f"(titulo.ilike.*{q}*,notas.ilike.*{q}*,descripcion.ilike.*{q}*)"
    if a.get("asignado_a"):
        params["asignado_a"] = f"eq.{uuid_valido(a['asignado_a'], 'asignado_a')}"
    if a.get("contacto_id"):
        params["contacto_id"] = f"eq.{id_texto(a['contacto_id'], 'contacto_id')}"
    if a.get("propiedad_id"):
        params["propiedad_id"] = f"eq.{uuid_valido(a['propiedad_id'], 'propiedad_id')}"
    if a["orden"] == "entrega":
        params["order"] = "fecha_entrega.desc.nullslast" if estado == "vencidas" else "fecha_entrega.asc.nullslast"
    elif a["orden"] == "actualizadas":
        params["order"] = "updated_at.desc.nullslast"
    else:
        params["order"] = "created_at.desc"
    filas = await c.leer("tareas", params)
    return {"tareas": filas, **pagina(filas, a["limite"], a["desplazamiento"])}


@operacion(nombre="tarea_ver", titulo="Ver tarea",
           descripcion="Detalle de una tarea con sus contactos e inmuebles vinculados.",
           modulo="tareas", accion="leer", metodo="GET", ruta="/tareas/{id}",
           propiedades={"id": ID}, requeridos=("id",))
async def tarea_ver(c, a):
    tid = uuid_valido(a["id"])
    filas = await c.leer("tareas", {"id": f"eq.{tid}", "select": "*", "limit": "1"})
    if not filas:
        raise ErrorCecil(404, "Esa tarea no existe o no tienes permiso para verla.")
    t = filas[0]
    t["contactos_vinculados"] = await c.leer("tareas_contactos", {"tarea_id": f"eq.{tid}", "select": "contacto_id"})
    t["inmuebles_vinculados"] = await c.leer("tareas_propiedades", {"tarea_id": f"eq.{tid}", "select": "propiedad_id"})
    return t


_CAMPOS_TAREA = {
    "titulo": texto("Título de la tarea o cita."),
    "descripcion": texto("Descripción."),
    "notas": texto("Notas."),
    "categoria": texto("Categoría (llamada, cita, visita, seguimiento…)."),
    "fecha": texto(f"Fecha de entrega ({FECHA}), hora de México."),
    "hora": texto("Hora HH:MM (24 h, hora de México). Por defecto 09:00."),
    "recordatorio_minutos_antes": entero("Minutos antes para el recordatorio.", minimum=0, maximum=10080),
}


@operacion(nombre="tarea_crear", titulo="Crear tarea",
           descripcion="Crea una tarea o cita, opcionalmente ligada a un contacto y/o un inmueble.",
           modulo="tareas", accion="escribir", metodo="POST", ruta="/tareas",
           propiedades={**_CAMPOS_TAREA, "contacto_id": texto("Contacto ligado."), "propiedad_id": texto("Inmueble ligado.")},
           requeridos=("titulo",),
           zapier=({"tipo": "accion", "clave": "crear_tarea", "etiqueta": "Crear tarea o cita",
                    "descripcion": "Crea una tarea en Cecil, ligada a un contacto o inmueble si quieres."},))
async def tarea_crear(c, a):
    fila = solo(a, {"titulo", "descripcion", "notas", "categoria", "recordatorio_minutos_antes"})
    if a.get("fecha"):
        fila["fecha_entrega"] = fecha_hora_local(a["fecha"], a.get("hora"))
    contacto_id = id_texto(a["contacto_id"], "contacto_id") if a.get("contacto_id") else None
    propiedad_id = uuid_valido(a["propiedad_id"], "propiedad_id") if a.get("propiedad_id") else None
    ahora = ahora_iso()
    fila.update({"user_id": c.user_id, "org_id": await c.org_id(), "contacto_id": contacto_id,
                 "propiedad_id": propiedad_id, "created_at": ahora, "updated_at": ahora})
    creada = await c.rest("POST", "tareas", json=fila, prefer="return=representation")
    if not creada:
        raise ErrorCecil(403, "No tienes permiso para crear tareas.")
    tarea = creada[0]
    if contacto_id:
        await c.rest("POST", "tareas_contactos", json={"user_id": c.user_id, "tarea_id": tarea["id"], "contacto_id": contacto_id})
    if propiedad_id:
        await c.rest("POST", "tareas_propiedades", json={"user_id": c.user_id, "tarea_id": tarea["id"], "propiedad_id": propiedad_id})
    return tarea


@operacion(nombre="tarea_actualizar", titulo="Actualizar tarea",
           descripcion="Cambia una tarea: título, fecha, notas o marcarla completada/pendiente.",
           modulo="tareas", accion="escribir", metodo="PATCH", ruta="/tareas/{id}",
           propiedades={"id": ID, **_CAMPOS_TAREA, "completada": booleano("true = completada; false = pendiente.")},
           requeridos=("id",),
           zapier=({"tipo": "accion", "clave": "actualizar_tarea", "etiqueta": "Actualizar o completar tarea",
                    "descripcion": "Cambia una tarea o la marca como completada."},))
async def tarea_actualizar(c, a):
    tid = uuid_valido(a["id"])
    cambios = solo(a, {"titulo", "descripcion", "notas", "categoria", "recordatorio_minutos_antes"})
    if a.get("fecha"):
        cambios["fecha_entrega"] = fecha_hora_local(a["fecha"], a.get("hora"))
        cambios.update({"sin_hora": False, "recordatorio_enviado": False})
    if a.get("completada") is not None:
        cambios["completada"] = a["completada"]
        cambios["fecha_completada"] = ahora_iso() if a["completada"] else None
    if not cambios:
        raise ErrorCecil(400, "No mandaste nada que cambiar.")
    cambios["updated_at"] = ahora_iso()
    filas = await c.rest("PATCH", "tareas", params={"id": f"eq.{tid}"}, json=cambios, prefer="return=representation")
    if not filas:
        raise ErrorCecil(404, "Esa tarea no existe o no tienes permiso para editarla.")
    return filas[0]


# ═══════════════════════════════════════════════════════════════════════════
# NOTAS / HISTORIAL
# ═══════════════════════════════════════════════════════════════════════════

@operacion(nombre="notas_listar", titulo="Notas e historial",
           descripcion="Historial (notas, cambios de estatus, tareas completadas, archivos) de un contacto o un inmueble, o lo más reciente de toda tu cuenta.",
           modulo="notas", accion="leer", metodo="GET", ruta="/notas",
           propiedades={"contacto_id": texto("Historial de este contacto."), "propiedad_id": texto("Historial de este inmueble."),
                        "tipo": texto("Solo este tipo (nota, cambio_estatus, archivo…)."),
                        "desde": texto("Desde (AAAA-MM-DD o ISO)."), "limite": LIMITE, "desplazamiento": DESPLAZAMIENTO},
           zapier=({"tipo": "trigger", "clave": "nota_nueva", "etiqueta": "Nueva nota en el historial",
                    "descripcion": "Se dispara cuando se agrega una nota o movimiento al historial.", "lista": "notas",
                    "args": {"limite": 50}},))
async def notas_listar(c, a):
    params: dict[str, Any] = {"select": "id,tipo,categoria,texto,contacto_id,propiedad_id,user_id,urgente,adjuntos,created_at",
                              "order": "created_at.desc", "limit": a["limite"], "offset": a["desplazamiento"]}
    if a.get("contacto_id"):
        params["contacto_id"] = f"eq.{id_texto(a['contacto_id'], 'contacto_id')}"
    if a.get("propiedad_id"):
        params["propiedad_id"] = f"eq.{uuid_valido(a['propiedad_id'], 'propiedad_id')}"
    if a.get("tipo"):
        params["tipo"] = f"eq.{busqueda(a['tipo'])}"
    if a.get("desde"):
        params["created_at"] = f"gte.{momento(a['desde'])}"
    filas = await c.leer("actividades", params)
    return {"notas": filas, **pagina(filas, a["limite"], a["desplazamiento"])}


@operacion(nombre="nota_crear", titulo="Agregar nota",
           descripcion="Agrega una nota al historial de un contacto o de un inmueble.",
           modulo="notas", accion="escribir", metodo="POST", ruta="/notas",
           propiedades={"texto": texto("Texto de la nota."), "contacto_id": texto("Contacto."),
                        "propiedad_id": texto("Inmueble."), "categoria": texto("Categoría (opcional).")},
           requeridos=("texto",),
           zapier=({"tipo": "accion", "clave": "agregar_nota", "etiqueta": "Agregar nota",
                    "descripcion": "Agrega una nota al historial de un contacto o inmueble."},))
async def nota_crear(c, a):
    if not a.get("contacto_id") and not a.get("propiedad_id"):
        raise ErrorCecil(400, "La nota necesita contacto_id o propiedad_id.")
    fila = {"user_id": c.user_id, "tipo": "nota", "texto": a["texto"][:10000], "org_id": await c.org_id(),
            "contacto_id": id_texto(a["contacto_id"], "contacto_id") if a.get("contacto_id") else None,
            "propiedad_id": uuid_valido(a["propiedad_id"], "propiedad_id") if a.get("propiedad_id") else None}
    if a.get("categoria"):
        fila["categoria"] = a["categoria"][:60]
    creada = await c.rest("POST", "actividades", json=fila, prefer="return=representation")
    if not creada:
        raise ErrorCecil(403, "No tienes permiso para agregar notas aquí.")
    return creada[0]


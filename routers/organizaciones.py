# ──────────────────────────────────────────────────────────────────────────
# routers/organizaciones.py · Broquer para empresas
# ──────────────────────────────────────────────────────────────────────────
# Todo lo de cuentas con varios usuarios vive aquí: miembros, invitaciones,
# roles y permisos.
#
# POR QUÉ ESTÁ AQUÍ Y NO EN main.py
#   Es autónomo (lee sus propias env vars) y se activa con 2 líneas en main.py,
#   igual que routers/agente.py. Así main.py casi no se toca.
#
# LA REGLA DE ORO DE ESTE ARCHIVO
#   El frontend NUNCA escribe en organizacion_miembros. Si pudiera, un agente
#   se auto-daría ver_telefonos desde la consola del navegador. Toda alta, baja
#   y cambio de permiso pasa por aquí, con service key y validando quién pide.
#
# Depende de: migracion-empresas.sql (paso 1) ya corrido.
# ──────────────────────────────────────────────────────────────────────────

import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List

import httpx
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel

from core.auth import get_user_id_from_token
from core.config import settings
from core.database import delete_rows, get_rows, patch_rows, post_rows
from core.database import call_service_rpc
from core.paises import heredar_pais
from core.permissions import ROLE_AGENT, VALID_ORG_ROLES, VALID_PERMISSIONS, default_permission

router = APIRouter()

# ── Infraestructura compartida ────────────────────────────────────────────
# Keep the router's historical helper contracts while Core owns environment
# names, privileged credentials and Supabase HTTP construction.
# Compatibility aliases used by the existing organization-context guard.
# Values come from Core; no environment name or fallback policy lives here.
SUPABASE_URL = settings.supabase_url
SUPABASE_SERVICE_KEY = settings.supabase_service_key
from core.marca_documentos import url_app as _marca_url
APP_URL = settings.app_url
PERMISOS_VALIDOS = set(VALID_PERMISSIONS)
ROLES_ORG_VALIDOS = set(VALID_ORG_ROLES)
DEFAULTS_AGENTE = {permission: default_permission(ROLE_AGENT, permission) for permission in VALID_PERMISSIONS}


async def _sb_get(tabla: str, params: dict) -> List[dict]:
    # Legacy contract: reads return [] on Supabase/configuration failure.
    try:
        return await get_rows(tabla, params, timeout=10)
    except Exception:
        return []


async def _sb_post(tabla: str, payload, prefer="return=representation") -> Optional[list]:
    try:
        rows = await post_rows(tabla, payload, prefer=prefer, timeout=10)
        return rows or None
    except httpx.HTTPStatusError as exc:
        response = exc.response
        raise HTTPException(
            status_code=500,
            detail=f"Supabase {response.status_code}: {response.text[:200]}",
        ) from exc


async def _sb_patch(tabla: str, params: dict, payload: dict) -> None:
    try:
        await patch_rows(tabla, params, payload, prefer="return=minimal", timeout=10)
    except httpx.HTTPStatusError as exc:
        response = exc.response
        raise HTTPException(
            status_code=500,
            detail=f"Supabase {response.status_code}: {response.text[:200]}",
        ) from exc


async def _sb_delete(tabla: str, params: dict) -> None:
    try:
        await delete_rows(tabla, params, timeout=10)
    except httpx.HTTPStatusError:
        # Preserve the historical delete helper contract, which ignored
        # non-success response statuses.
        return None


# ══════════════════════════════════════════════════════════════════════════
# HELPERS PÚBLICOS — main.py y agente.py importan de aquí
# ══════════════════════════════════════════════════════════════════════════

async def get_org_context(user_id: str) -> Optional[Dict[str, Any]]:
    """El contexto de organización de un usuario. Esto es lo que main.py necesita
    para saber a qué org pertenece cada registro que crea.

    Devuelve {org_id, rol_org, permisos, activo, org_nombre, org_tipo, org_activo}
    o None si el usuario no tiene membresía (no debería pasar tras la migración).
    """
    if not user_id or not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    rows = await _sb_get("organizacion_miembros", {
        "user_id": f"eq.{user_id}",
        "activo": "eq.true",
        "select": "org_id,rol_org,permisos,activo,created_at",
        "order": "created_at.desc",
    })
    if not rows:
        return None
    # Lo normal es una sola fila activa por usuario, pero cuentas migradas a
    # empresa pueden arrastrar una fila vieja que nunca se desactivó. Ante la
    # ambigüedad, gana la membresía de dueño (la cuenta que se convirtió a
    # empresa); si ninguna es dueño, la más reciente.
    m = next((r for r in rows if r.get("rol_org") == "owner"), rows[0])

    # Segunda query en vez de join embebido: PostgREST necesita tener la FK en
    # su cache de esquema para resolver organizaciones(...), y recién creada la
    # tabla a veces no la reconoce hasta un reload. Dos queries simples nunca
    # fallan por eso.
    org = {}
    if m.get("org_id"):
        orows = await _sb_get("organizaciones", {
            "id": f"eq.{m['org_id']}",
            "select": "nombre,tipo,activo,plan,asientos_max,vence_el",
            "limit": "1",
        })
        if orows:
            org = orows[0]

    return {
        "org_id": m.get("org_id"),
        "rol_org": m.get("rol_org") or "agente",
        "permisos": m.get("permisos") or {},
        "activo": bool(m.get("activo")),
        "org_nombre": org.get("nombre"),
        "org_tipo": org.get("tipo") or "personal",
        "org_activo": bool(org.get("activo", True)),
        "org_plan": org.get("plan"),
        "asientos_max": org.get("asientos_max"),
        "vence_el": org.get("vence_el"),
    }


async def get_org_id_for_user(user_id: str) -> Optional[str]:
    """Atajo: solo el org_id. Esto es lo que va en cada INSERT de main.py."""
    ctx = await get_org_context(user_id)
    return ctx["org_id"] if ctx else None


def permiso_efectivo(ctx: Dict[str, Any], clave: str) -> bool:
    """Espejo en Python de org_permiso() de Postgres. Se usa para decisiones del
    backend (ej. si un PDF lleva comisiones). NO es el candado — el candado real
    es la base de datos. Esto es conveniencia, no seguridad.
    """
    if not ctx or not ctx.get("activo"):
        return False
    if ctx.get("rol_org") in ("owner", "admin"):
        return True
    override = (ctx.get("permisos") or {}).get(clave)
    if isinstance(override, bool):
        return override
    return DEFAULTS_AGENTE.get(clave, False)


async def exigir_gestion_integraciones(request: Request) -> str:
    """Portero de EasyBroker y Facebook. Lo importa main.py.

    Estas cuentas son de la empresa, no de la persona: si un agente cualquiera
    pudiera desconectarlas, deja al equipo entero sin inventario ni anuncios.
    Pasan el dueño, los admins, y el agente a quien el dueño le haya prendido
    `gestionar_integraciones`.
    """
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    ctx = await get_org_context(user_id)
    if not ctx:
        raise HTTPException(status_code=403, detail="Tu cuenta no está configurada. Contacta a soporte.")
    if not permiso_efectivo(ctx, "gestionar_integraciones"):
        raise HTTPException(
            status_code=403,
            detail="Solo el dueño de la cuenta puede conectar o desconectar EasyBroker y Facebook. "
                   "Pídele que te dé el permiso desde Equipo.")
    return user_id


async def _exigir_admin_org(request: Request) -> Dict[str, Any]:
    """Verifica que quien pide sea owner o admin de su org. Devuelve su contexto."""
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    ctx = await get_org_context(user_id)
    if not ctx:
        raise HTTPException(status_code=403, detail="No perteneces a ninguna cuenta.")
    if ctx["rol_org"] not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="Solo el administrador de la cuenta puede hacer esto.")
    ctx["user_id"] = user_id
    return ctx


async def _exigir_miembro_org_empresa(request: Request) -> Dict[str, Any]:
    """Verifica que quien pide sea miembro activo de una org de tipo empresa.
    A diferencia de _exigir_admin_org, cualquier rol (owner/admin/agente) pasa:
    asignar clientes es una tarea de equipo, no una acción administrativa.
    """
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    ctx = await get_org_context(user_id)
    if not ctx or not ctx.get("activo"):
        raise HTTPException(status_code=403, detail="No perteneces a ninguna cuenta.")
    if ctx["org_tipo"] != "empresa":
        raise HTTPException(status_code=403, detail="Asignar clientes solo está disponible para cuentas de empresa.")
    ctx["user_id"] = user_id
    return ctx


# ══════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ══════════════════════════════════════════════════════════════════════════

@router.get("/org")
async def mi_organizacion(request: Request):
    """Contexto de la org del usuario + sus permisos ya resueltos.
    El frontend lo usa para pintar la UI (esconder columnas, etc). Recuerda:
    esconder en la UI es cosmético; el candado de verdad está en Postgres.
    """
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    ctx = await get_org_context(user_id)
    if not ctx:
        return {"tiene_org": False}

    return {
        "tiene_org": True,
        "org_id": ctx["org_id"],
        "nombre": ctx["org_nombre"],
        "tipo": ctx["org_tipo"],
        "plan": ctx["org_plan"],
        "es_empresa": ctx["org_tipo"] == "empresa",
        "rol_org": ctx["rol_org"],
        "es_admin": ctx["rol_org"] in ("owner", "admin"),
        "permisos": {k: permiso_efectivo(ctx, k) for k in PERMISOS_VALIDOS},
    }


@router.get("/org/miembros")
async def listar_miembros(request: Request):
    """Lista del equipo. Cualquier miembro puede ver quiénes son sus compañeros;
    solo el admin ve el detalle de permisos de cada quien.
    """
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    ctx = await get_org_context(user_id)
    if not ctx:
        raise HTTPException(status_code=403, detail="No perteneces a ninguna cuenta.")

    es_admin = ctx["rol_org"] in ("owner", "admin")

    miembros = await _sb_get("organizacion_miembros", {
        "org_id": f"eq.{ctx['org_id']}",
        "select": "id,user_id,rol_org,permisos,activo,created_at",
        "order": "created_at.asc",
    })
    if not miembros:
        return {"miembros": [], "es_admin": es_admin}

    ids = ",".join(m["user_id"] for m in miembros)
    perfiles = await _sb_get("usuarios", {
        "id": f"in.({ids})",
        "select": "id,nombre,email,telefono",
    })
    by_id = {p["id"]: p for p in perfiles}

    out = []
    for m in miembros:
        p = by_id.get(m["user_id"], {})
        fila = {
            "id": m["id"],
            "user_id": m["user_id"],
            "nombre": p.get("nombre") or "",
            "email": p.get("email") or "",
            "rol_org": m["rol_org"],
            "activo": m["activo"],
            "soy_yo": m["user_id"] == user_id,
        }
        if es_admin:
            ctx_m = {"rol_org": m["rol_org"], "permisos": m.get("permisos") or {}, "activo": m["activo"]}
            fila["permisos"] = {k: permiso_efectivo(ctx_m, k) for k in PERMISOS_VALIDOS}
        out.append(fila)

    return {"miembros": out, "es_admin": es_admin, "asientos_max": ctx.get("asientos_max")}


@router.get("/auth/correo-existe")
async def correo_existe(email: str = ""):
    """Público. Lo usa la pantalla de registro para avisar en el momento si el
    correo ya tiene cuenta, en lugar del mensaje ambiguo de "revisa tu correo".
    Solo responde sí/no — no expone ningún dato de la cuenta.
    """
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        return {"existe": False}
    filas = await _sb_get("usuarios", {"email": f"eq.{email}", "select": "id", "limit": "1"})
    return {"existe": bool(filas)}


CUENTA_EXISTENTE = "Este usuario ya tiene cuenta de Cecil. Por favor elige otro correo."


async def _estado_cuenta(email: str) -> Dict[str, Any]:
    """Qué cuenta hay detrás de un correo (ver estado_cuenta_invitacion en SQL).

    A diferencia de _sb_get, aquí una falla NO se confunde con "no hay cuenta":
    si la base no contesta, no se invita ni se acepta a nadie.
    """
    try:
        estado = await call_service_rpc("estado_cuenta_invitacion", {"p_email": email}, timeout=10)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="No pudimos revisar ese correo. Intenta de nuevo.") from exc
    if not isinstance(estado, dict) or "existe" not in estado:
        raise HTTPException(status_code=503, detail="No pudimos revisar ese correo. Intenta de nuevo.")
    return estado


def _registro_sin_terminar(estado: Dict[str, Any], org_id: str) -> bool:
    """La cuenta nació de una invitación de ESTA empresa y todavía no tiene nada
    propio. El registro siempre crea antes una cuenta individual vacía."""
    return bool(estado.get("existe") and estado.get("vacia") and estado.get("invitacion_org") == org_id)


class InvitarReq(BaseModel):
    email: str
    rol_org: str = "agente"
    permisos: Optional[Dict[str, bool]] = None


@router.post("/org/invitar")
async def invitar(req: InvitarReq, request: Request):
    """Crea una invitación y devuelve el link para compartirlo.
    No manda correo todavía — el admin copia el link y lo pasa por donde quiera.

    Una cuenta que ya existe no puede unirse: el correo tiene que ser nuevo. La
    única excepción es quien se registró con un enlace de esta misma empresa y
    no terminó: a esa persona se le puede generar otro.
    """
    ctx = await _exigir_admin_org(request)

    email = re.sub(r"\s", "", req.email or "").lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Correo inválido.")

    if req.rol_org not in ("admin", "agente"):
        raise HTTPException(status_code=400, detail="El rol debe ser admin o agente.")

    # Solo las cuentas de empresa tienen equipo.
    if ctx["org_tipo"] != "empresa":
        raise HTTPException(
            status_code=403,
            detail="Tu cuenta es individual. Contáctanos para cambiar a Broquer para empresas.")

    estado = await _estado_cuenta(email)
    if estado["existe"]:
        if estado.get("org_id") == ctx["org_id"]:
            raise HTTPException(status_code=400, detail=(
                "Esa persona ya está en tu equipo." if estado.get("activo") else
                "Esa persona está dada de baja en tu equipo. Reactívala desde Equipo."))
        if not _registro_sin_terminar(estado, ctx["org_id"]):
            raise HTTPException(status_code=400, detail=CUENTA_EXISTENTE)

    # Límite de asientos contratados. La invitación anterior al mismo correo se
    # reemplaza más abajo, así que no ocupa otro lugar.
    if ctx.get("asientos_max"):
        actuales = await _sb_get("organizacion_miembros", {
            "org_id": f"eq.{ctx['org_id']}", "activo": "eq.true", "select": "id",
        })
        pendientes = await _sb_get("organizacion_invitaciones", {
            "org_id": f"eq.{ctx['org_id']}", "aceptada_el": "is.null", "select": "id,email",
        })
        otras = [p for p in pendientes if (p.get("email") or "").strip().lower() != email]
        if len(actuales) + len(otras) >= int(ctx["asientos_max"]):
            raise HTTPException(
                status_code=400,
                detail=f"Ya usaste tus {ctx['asientos_max']} lugares. Contáctanos para ampliar.")

    permisos = {}
    for k, v in (req.permisos or {}).items():
        if k in PERMISOS_VALIDOS and isinstance(v, bool):
            permisos[k] = v

    # Reemplaza cualquier invitación pendiente al mismo correo.
    await _sb_delete("organizacion_invitaciones", {
        "org_id": f"eq.{ctx['org_id']}", "email": f"eq.{email}", "aceptada_el": "is.null",
    })

    token = secrets.token_urlsafe(24)
    filas = await _sb_post("organizacion_invitaciones", {
        "org_id": ctx["org_id"],
        "email": email,
        "rol_org": req.rol_org,
        "permisos": permisos,
        "token": token,
        "invitado_por": ctx["user_id"],
        "expira_el": (datetime.now(timezone.utc) + timedelta(days=14)).isoformat(),
    })

    inv = (filas or [{}])[0]
    return {
        "ok": True,
        "email": email,
        "link": f"{_marca_url(APP_URL)}/unirse.html?inv={token}",
        "expira_el": inv.get("expira_el"),
    }


@router.get("/org/invitaciones")
async def listar_invitaciones(request: Request):
    ctx = await _exigir_admin_org(request)
    filas = await _sb_get("organizacion_invitaciones", {
        "org_id": f"eq.{ctx['org_id']}",
        "aceptada_el": "is.null",
        "select": "id,email,rol_org,token,expira_el,created_at",
        "order": "created_at.desc",
    })
    ahora = datetime.now(timezone.utc)
    out = []
    for f in filas:
        try:
            vencida = datetime.fromisoformat(f["expira_el"].replace("Z", "+00:00")) < ahora
        except Exception:
            vencida = False
        out.append({
            "id": f["id"],
            "email": f["email"],
            "rol_org": f["rol_org"],
            "link": f"{_marca_url(APP_URL)}/unirse.html?inv={f['token']}",
            "expira_el": f["expira_el"],
            "vencida": vencida,
        })
    return {"invitaciones": out}


@router.delete("/org/invitacion/{inv_id}")
async def cancelar_invitacion(inv_id: str, request: Request):
    ctx = await _exigir_admin_org(request)
    await _sb_delete("organizacion_invitaciones", {
        "id": f"eq.{inv_id}", "org_id": f"eq.{ctx['org_id']}", "aceptada_el": "is.null",
    })
    return {"ok": True}


class AceptarReq(BaseModel):
    token: str


@router.get("/org/invitacion/{token}")
async def ver_invitacion(token: str):
    """Público: unirse.html y login.html lo llaman para mostrar quién invita.

    `cuenta` dice qué sigue: 'nueva' (crear la cuenta), 'pendiente' (se registró
    con un enlace de esta empresa y falta terminar) o 'existente' (ese correo ya
    tenía cuenta: no puede unirse).
    """
    filas = await _sb_get("organizacion_invitaciones", {
        "token": f"eq.{token}",
        "aceptada_el": "is.null",
        "select": "org_id,email,rol_org,expira_el",
        "limit": "1",
    })
    if not filas:
        return {"valida": False}
    f = filas[0]
    try:
        if datetime.fromisoformat(f["expira_el"].replace("Z", "+00:00")) < datetime.now(timezone.utc):
            return {"valida": False, "razon": "vencida"}
    except Exception:
        pass

    empresa = None
    if f.get("org_id"):
        orows = await _sb_get("organizaciones", {"id": f"eq.{f['org_id']}", "select": "nombre", "limit": "1"})
        if orows:
            empresa = orows[0].get("nombre")

    estado = await _estado_cuenta(f["email"])
    cuenta = "nueva"
    if estado["existe"]:
        cuenta = "pendiente" if _registro_sin_terminar(estado, f["org_id"]) else "existente"

    return {
        "valida": True,
        "email": f["email"],
        "empresa": empresa,
        "rol_org": f["rol_org"],
        "cuenta": cuenta,
    }


@router.post("/org/aceptar-invitacion")
async def aceptar_invitacion(req: AceptarReq, request: Request):
    """Lo llama unirse.html cuando la persona ya creó su cuenta con el enlace.

    Se valida todo otra vez: solo entra una cuenta creada a partir de una
    invitación de esta empresa y sin datos propios. OJO: el registro crea antes
    una cuenta individual vacía; eso no la bloquea, y aquí mismo se borra.
    """
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")

    filas = await _sb_get("organizacion_invitaciones", {
        "token": f"eq.{req.token}", "aceptada_el": "is.null",
        "select": "id,org_id,email,rol_org,permisos,expira_el", "limit": "1",
    })
    if not filas:
        raise HTTPException(status_code=400, detail="Esa invitación ya no es válida.")
    inv = filas[0]

    try:
        if datetime.fromisoformat(inv["expira_el"].replace("Z", "+00:00")) < datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="La invitación venció. Pide una nueva.")
    except HTTPException:
        raise
    except Exception:
        pass

    # El correo debe coincidir: si no, cualquiera con el link entra al equipo.
    perfil = await _sb_get("usuarios", {"id": f"eq.{user_id}", "select": "email", "limit": "1"})
    if not perfil or (perfil[0].get("email") or "").strip().lower() != inv["email"].strip().lower():
        raise HTTPException(status_code=403, detail="Esta invitación es para otro correo.")

    estado = await _estado_cuenta(inv["email"])
    if estado.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="Esta invitación es para otro correo.")
    if estado.get("org_id") == inv["org_id"]:
        raise HTTPException(status_code=400, detail=(
            "Ya eres parte de este equipo." if estado.get("activo") else
            "Tu acceso a este equipo está dado de baja. Pide al administrador que te reactive."))
    if not _registro_sin_terminar(estado, inv["org_id"]):
        raise HTTPException(status_code=400, detail=(
            "Este correo ya tenía cuenta de Cecil y no puede unirse a una empresa. "
            "Pide una invitación con otro correo."))

    # Su cuenta individual está vacía (lo acaba de confirmar la base): la
    # membresía se mueve a la empresa y esa cuenta vacía se borra.
    org_previa = estado.get("org_id")
    if org_previa:
        await _sb_patch("organizacion_miembros", {
            "user_id": f"eq.{user_id}", "org_id": f"eq.{org_previa}",
        }, {
            "org_id": inv["org_id"],
            "rol_org": inv["rol_org"],
            "permisos": inv.get("permisos") or {},
            "activo": True,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
    else:
        await _sb_post("organizacion_miembros", {
            "org_id": inv["org_id"],
            "user_id": user_id,
            "rol_org": inv["rol_org"],
            "permisos": inv.get("permisos") or {},
        }, prefer="return=minimal")

    await _sb_patch("organizacion_invitaciones", {"id": f"eq.{inv['id']}"}, {
        "aceptada_el": datetime.now(timezone.utc).isoformat(),
    })

    # El equipo trabaja en el país del dueño de la empresa.
    dueno = await _sb_get("organizaciones", {"id": f"eq.{inv['org_id']}", "select": "owner_id", "limit": "1"})
    if dueno and dueno[0].get("owner_id"):
        await heredar_pais(user_id, dueno[0]["owner_id"])

    if org_previa:
        await _sb_delete("organizaciones", {
            "id": f"eq.{org_previa}", "owner_id": f"eq.{user_id}", "tipo": "neq.empresa",
        })

    return {"ok": True, "org_id": inv["org_id"]}


# ══════════════════════════════════════════════════════════════════════════
# VENTANA ÚNICA — conservar los datos de la cuenta anterior o ver lo mismo que
# el equipo. Solo existe para quien tenga fila en elecciones_datos_empresa. La
# elección es definitiva; el candado vive en RLS y en core/alcance_datos.py.
# ══════════════════════════════════════════════════════════════════════════

class EleccionDatosReq(BaseModel):
    eleccion: str


async def _filas_eleccion(params: dict) -> List[dict]:
    try:
        return await get_rows("elecciones_datos_empresa", params, timeout=10)
    except (httpx.HTTPError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Algo salió mal. Intenta de nuevo.") from exc


async def _exigir_sesion(request: Request) -> str:
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    return user_id


@router.get("/org/datos-anteriores")
async def datos_anteriores(request: Request):
    """¿Le toca elegir a esta persona? ¿Hay un aviso para el dueño?"""
    user_id = await _exigir_sesion(request)
    propia = await _filas_eleccion({"user_id": f"eq.{user_id}", "eleccion": "is.null", "select": "org_id", "limit": "1"})
    ctx = await get_org_context(user_id)
    ventana = bool(propia and ctx and ctx["org_id"] == propia[0]["org_id"] and ctx["org_tipo"] == "empresa")
    aviso = None
    if ctx and ctx["rol_org"] == "owner":
        filas = await _filas_eleccion({
            "org_id": f"eq.{ctx['org_id']}", "eleccion": "eq.conservar", "aviso_visto_el": "is.null",
            "select": "nombre", "limit": "1"})
        if filas:
            aviso = f"{filas[0]['nombre']} decidió conservar los contactos e inmuebles de su cuenta anterior."
    return {"ventana": ventana, "aviso": aviso}


@router.post("/org/datos-anteriores")
async def elegir_datos_anteriores(req: EleccionDatosReq, request: Request):
    """Guarda la elección. Una sola vez: la segunda responde 409."""
    user_id = await _exigir_sesion(request)
    if req.eleccion not in ("conservar", "equipo"):
        raise HTTPException(status_code=400, detail="Elección inválida.")
    ctx = await get_org_context(user_id)
    if not ctx or ctx["org_tipo"] != "empresa":
        raise HTTPException(status_code=403, detail="Esta elección no aplica a tu cuenta.")
    try:
        filas = await patch_rows("elecciones_datos_empresa", {
            "user_id": f"eq.{user_id}", "org_id": f"eq.{ctx['org_id']}", "eleccion": "is.null",
        }, {
            "eleccion": req.eleccion, "elegida_el": datetime.now(timezone.utc).isoformat(),
        }, prefer="return=representation", timeout=10)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="No se pudo guardar. Intenta de nuevo.") from exc
    if not filas:
        if await _filas_eleccion({"user_id": f"eq.{user_id}", "select": "user_id", "limit": "1"}):
            raise HTTPException(status_code=409, detail="Ya habías elegido.")
        raise HTTPException(status_code=403, detail="Esta elección no aplica a tu cuenta.")
    return {"ok": True, "eleccion": req.eleccion}


@router.post("/org/datos-anteriores/aviso-visto")
async def aviso_datos_visto(request: Request):
    """El dueño cerró el aviso."""
    user_id = await _exigir_sesion(request)
    ctx = await get_org_context(user_id)
    if not ctx or ctx["rol_org"] != "owner":
        raise HTTPException(status_code=403, detail="Solo el dueño de la cuenta puede hacer esto.")
    await _sb_patch("elecciones_datos_empresa", {
        "org_id": f"eq.{ctx['org_id']}", "eleccion": "eq.conservar", "aviso_visto_el": "is.null",
    }, {"aviso_visto_el": datetime.now(timezone.utc).isoformat()})
    return {"ok": True}


class RolReq(BaseModel):
    user_id: str
    rol_org: str


@router.post("/org/miembro/rol")
async def cambiar_rol(req: RolReq, request: Request):
    ctx = await _exigir_admin_org(request)

    if req.rol_org not in ("admin", "agente"):
        raise HTTPException(status_code=400, detail="El rol debe ser admin o agente.")

    objetivo = await _sb_get("organizacion_miembros", {
        "user_id": f"eq.{req.user_id}", "org_id": f"eq.{ctx['org_id']}",
        "select": "id,rol_org", "limit": "1",
    })
    if not objetivo:
        raise HTTPException(status_code=404, detail="Esa persona no está en tu equipo.")

    if objetivo[0]["rol_org"] == "owner":
        raise HTTPException(status_code=400, detail="No se puede cambiar el rol del dueño de la cuenta.")
    if req.user_id == ctx["user_id"]:
        raise HTTPException(status_code=400, detail="No puedes cambiar tu propio rol.")

    await _sb_patch("organizacion_miembros", {"id": f"eq.{objetivo[0]['id']}"}, {
        "rol_org": req.rol_org,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True}


class PermisosReq(BaseModel):
    user_id: str
    permisos: Dict[str, bool]


@router.post("/org/miembro/permisos")
async def cambiar_permisos(req: PermisosReq, request: Request):
    """Aquí es donde el admin decide quién ve los teléfonos de los propietarios."""
    ctx = await _exigir_admin_org(request)

    limpios = {}
    for k, v in (req.permisos or {}).items():
        if k not in PERMISOS_VALIDOS:
            raise HTTPException(status_code=400, detail=f"Permiso desconocido: {k}")
        if not isinstance(v, bool):
            raise HTTPException(status_code=400, detail=f"El permiso {k} debe ser verdadero o falso.")
        limpios[k] = v

    objetivo = await _sb_get("organizacion_miembros", {
        "user_id": f"eq.{req.user_id}", "org_id": f"eq.{ctx['org_id']}",
        "select": "id,rol_org", "limit": "1",
    })
    if not objetivo:
        raise HTTPException(status_code=404, detail="Esa persona no está en tu equipo.")

    if req.user_id == ctx["user_id"]:
        raise HTTPException(status_code=400, detail="No puedes cambiarte tus propios permisos.")
    if objetivo[0]["rol_org"] in ("owner", "admin"):
        raise HTTPException(
            status_code=400,
            detail="Los administradores ven todo por definición. Bájalo a agente si quieres limitarlo.")

    await _sb_patch("organizacion_miembros", {"id": f"eq.{objetivo[0]['id']}"}, {
        "permisos": limpios,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True, "permisos": limpios}


class ActivoReq(BaseModel):
    user_id: str
    activo: bool


@router.post("/org/miembro/activo")
async def cambiar_activo(req: ActivoReq, request: Request):
    """Dar de baja a alguien sin borrar su historial. Al quedar inactivo,
    mi_org() le devuelve null y deja de ver TODO al instante.
    """
    ctx = await _exigir_admin_org(request)

    objetivo = await _sb_get("organizacion_miembros", {
        "user_id": f"eq.{req.user_id}", "org_id": f"eq.{ctx['org_id']}",
        "select": "id,rol_org", "limit": "1",
    })
    if not objetivo:
        raise HTTPException(status_code=404, detail="Esa persona no está en tu equipo.")
    if objetivo[0]["rol_org"] == "owner":
        raise HTTPException(status_code=400, detail="No se puede dar de baja al dueño de la cuenta.")
    if req.user_id == ctx["user_id"]:
        raise HTTPException(status_code=400, detail="No puedes darte de baja a ti mismo.")

    await _sb_patch("organizacion_miembros", {"id": f"eq.{objetivo[0]['id']}"}, {
        "activo": bool(req.activo),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True, "activo": bool(req.activo)}


class NombreReq(BaseModel):
    nombre: str


@router.post("/org/nombre")
async def cambiar_nombre(req: NombreReq, request: Request):
    ctx = await _exigir_admin_org(request)
    nombre = (req.nombre or "").strip()
    if len(nombre) < 2:
        raise HTTPException(status_code=400, detail="El nombre es muy corto.")
    await _sb_patch("organizaciones", {"id": f"eq.{ctx['org_id']}"}, {
        "nombre": nombre[:120],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True, "nombre": nombre[:120]}


# ══════════════════════════════════════════════════════════════════════════
# ADMIN DE BROQUER (staff interno) — convertir una cuenta en empresa
# Como el precio se negocia por cliente, no hay checkout: tú activas la empresa
# a mano desde admin.html. Exige usuarios.rol = 'admin' (staff de Broquer),
# que NO es lo mismo que rol_org = 'admin' (admin de una empresa cliente).
# ══════════════════════════════════════════════════════════════════════════

async def _exigir_staff_broquer(request: Request) -> str:
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="No autenticado")
    filas = await _sb_get("usuarios", {"id": f"eq.{user_id}", "select": "rol", "limit": "1"})
    if not filas or filas[0].get("rol") != "admin":
        raise HTTPException(status_code=403, detail="Solo administradores de Broquer.")
    return user_id


class ConvertirReq(BaseModel):
    user_id: str
    nombre: str
    asientos_max: Optional[int] = None
    plan: Optional[str] = "Empresas"
    dias: Optional[int] = None


@router.post("/admin/org/convertir")
async def convertir_a_empresa(req: ConvertirReq, request: Request):
    """Convierte la cuenta de alguien en una empresa. Su org personal se vuelve
    de tipo 'empresa' y ya puede invitar a su equipo.
    """
    await _exigir_staff_broquer(request)

    ctx = await get_org_context(req.user_id)
    if not ctx:
        # Sin membresía activa. Pasa cuando alguien estuvo en un equipo y fue
        # dado de baja (su org personal se borró al unirse), o cuando su cuenta
        # es previa a la migración de organizaciones. Aquí se le aprovisiona
        # su org sobre la marcha en vez de tronar.
        perfil = await _sb_get("usuarios", {"id": f"eq.{req.user_id}", "select": "id", "limit": "1"})
        if not perfil:
            raise HTTPException(status_code=404, detail="Ese usuario no existe en Broquer.")

        ahora = datetime.now(timezone.utc).isoformat()
        memb = await _sb_get("organizacion_miembros", {
            "user_id": f"eq.{req.user_id}", "select": "id,org_id", "limit": "1",
        })

        org_id = None
        if memb and memb[0].get("org_id"):
            # ¿Su membresía (inactiva) apunta a una org que es suya? Reactívala.
            orows = await _sb_get("organizaciones", {
                "id": f"eq.{memb[0]['org_id']}", "select": "id,owner_id", "limit": "1",
            })
            if orows and orows[0].get("owner_id") == req.user_id:
                org_id = orows[0]["id"]

        if not org_id:
            # Org nueva para él. Si su membresía vieja apunta a la empresa de
            # otro, NO se toca esa empresa: se le crea la suya propia.
            creada = await _sb_post("organizaciones", {
                "nombre": (req.nombre or "").strip()[:120] or "Mi inmobiliaria",
                "tipo": "empresa",
                "owner_id": req.user_id,
                "activo": True,
            })
            if not creada:
                raise HTTPException(status_code=500, detail="No se pudo crear la organización.")
            org_id = creada[0]["id"]

        if memb:
            await _sb_patch("organizacion_miembros", {"id": f"eq.{memb[0]['id']}"}, {
                "org_id": org_id, "rol_org": "owner", "activo": True, "updated_at": ahora,
            })
        else:
            await _sb_post("organizacion_miembros", {
                "org_id": org_id, "user_id": req.user_id, "rol_org": "owner",
            }, prefer="return=minimal")

        ctx = {"org_id": org_id, "org_nombre": (req.nombre or "").strip()[:120] or None}

    payload = {
        "tipo": "empresa",
        "nombre": (req.nombre or "").strip()[:120] or ctx["org_nombre"],
        "plan": req.plan or "Empresas",
        "activo": True,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if req.asientos_max is not None:
        payload["asientos_max"] = int(req.asientos_max)
    if req.dias:
        payload["vence_el"] = (datetime.now(timezone.utc) + timedelta(days=int(req.dias))).isoformat()

    await _sb_patch("organizaciones", {"id": f"eq.{ctx['org_id']}"}, payload)

    # El titular debe ser owner para poder invitar.
    await _sb_patch("organizacion_miembros", {"user_id": f"eq.{req.user_id}"}, {"rol_org": "owner"})

    return {"ok": True, "org_id": ctx["org_id"], "nombre": payload["nombre"]}


class DesconvertirReq(BaseModel):
    user_id: str


@router.post("/admin/org/desconvertir")
async def quitar_estatus_empresa(req: DesconvertirReq, request: Request):
    """Regresa la empresa de alguien a cuenta individual. El dueño conserva
    TODO lo que vive en la org (inventario, contactos); los demás miembros
    quedan dados de baja y pierden acceso al instante — igual que una baja
    normal del equipo. Las invitaciones pendientes se cancelan.
    """
    await _exigir_staff_broquer(request)

    ctx = await get_org_context(req.user_id)
    if not ctx:
        raise HTTPException(status_code=404, detail="Ese usuario no tiene cuenta.")
    if (ctx.get("org_tipo") or "personal") != "empresa":
        raise HTTPException(status_code=400, detail="Esa cuenta ya es individual.")

    org = await _sb_get("organizaciones", {
        "id": f"eq.{ctx['org_id']}", "select": "id,owner_id", "limit": "1",
    })
    if not org or org[0].get("owner_id") != req.user_id:
        raise HTTPException(status_code=400, detail="Ese usuario no es el dueño de la empresa.")

    ahora = datetime.now(timezone.utc).isoformat()

    # Baja de todos los miembros menos el dueño.
    miembros = await _sb_get("organizacion_miembros", {
        "org_id": f"eq.{ctx['org_id']}", "activo": "eq.true", "select": "id,user_id",
    })
    dados_de_baja = 0
    for m in miembros:
        if m.get("user_id") == req.user_id:
            continue
        await _sb_patch("organizacion_miembros", {"id": f"eq.{m['id']}"}, {
            "activo": False, "updated_at": ahora,
        })
        dados_de_baja += 1

    # Invitaciones pendientes fuera.
    await _sb_delete("organizacion_invitaciones", {
        "org_id": f"eq.{ctx['org_id']}", "aceptada_el": "is.null",
    })

    # La org regresa a personal. El plan y los asientos se limpian.
    await _sb_patch("organizaciones", {"id": f"eq.{ctx['org_id']}"}, {
        "tipo": "personal",
        "plan": None,
        "asientos_max": None,
        "vence_el": None,
        "updated_at": ahora,
    })

    return {"ok": True, "org_id": ctx["org_id"], "miembros_dados_de_baja": dados_de_baja}


@router.get("/admin/org/lista")
async def listar_organizaciones(request: Request):
    """Todas las empresas, con su conteo de miembros. Para admin.html."""
    await _exigir_staff_broquer(request)

    orgs = await _sb_get("organizaciones", {
        "tipo": "eq.empresa",
        "select": "id,nombre,owner_id,plan,asientos_max,activo,vence_el,created_at",
        "order": "created_at.desc",
    })
    if not orgs:
        return {"organizaciones": []}

    ids = ",".join(o["id"] for o in orgs)
    miembros = await _sb_get("organizacion_miembros", {"org_id": f"in.({ids})", "select": "org_id,activo"})

    conteo = {}
    for m in miembros:
        if m.get("activo"):
            conteo[m["org_id"]] = conteo.get(m["org_id"], 0) + 1

    for o in orgs:
        o["miembros"] = conteo.get(o["id"], 0)

    return {"organizaciones": orgs}


# ═══════════════════════════════════════════════════════════════════════════
# ASIGNACIÓN DE AGENTE RESPONSABLE (Broquer para Empresas)
# Solo owner/admin pueden asignar o reasignar. La columna asignado_a es una
# etiqueta de responsabilidad: no cambia el dueño (user_id). En contactos sí
# garantiza visibilidad: el agente asignado puede seguir viendo ese contacto
# aunque el dueño le haya apagado "ver contactos del equipo" (ver
# migracion-contactos-asignados-visibles.sql, política adicional de RLS en
# Supabase sobre `contactos`).
# ═══════════════════════════════════════════════════════════════════════════

_TABLAS_ASIGNABLES = ("contactos", "propiedades", "tareas")


class AsignarReq(BaseModel):
    tabla: str
    ids: List[str]
    agente_user_id: Optional[str] = None  # None = quitar asignación


@router.post("/org/asignar")
async def asignar_agente(req: AsignarReq, request: Request):
    """Asigna (o desasigna con agente_user_id=null) registros a un agente."""
    ctx = await _exigir_miembro_org_empresa(request)

    if req.tabla not in _TABLAS_ASIGNABLES:
        raise HTTPException(status_code=400, detail="Tabla no válida.")
    ids = [str(i).strip() for i in (req.ids or []) if str(i).strip()]
    if not ids:
        raise HTTPException(status_code=400, detail="No hay registros que asignar.")
    if len(ids) > 500:
        raise HTTPException(status_code=400, detail="Máximo 500 registros por operación.")

    # El agente destino debe ser miembro ACTIVO de la misma empresa
    if req.agente_user_id:
        m = await _sb_get("organizacion_miembros", {
            "org_id": f"eq.{ctx['org_id']}",
            "user_id": f"eq.{req.agente_user_id}",
            "activo": "eq.true",
            "select": "user_id", "limit": "1",
        })
        if not m:
            raise HTTPException(status_code=400, detail="Ese agente no pertenece a tu empresa o está desactivado.")

    # PATCH acotado SIEMPRE a la org del admin: imposible tocar filas ajenas
    lista = ",".join(f'"{i}"' for i in ids)
    await _sb_patch(req.tabla, {
        "id": f"in.({lista})",
        "org_id": f"eq.{ctx['org_id']}",
    }, {
        "asignado_a": req.agente_user_id,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True, "asignados": len(ids)}


# ═══════════════════════════════════════════════════════════════════════════
# CLIENTES LIGADOS A TAREAS DE OTRO MIEMBRO DEL EQUIPO
# Cuando un compañero te asigna una tarea ligada a SU cliente y tú no tienes
# permiso de "ver contactos del equipo", la base de datos (RLS) no te deja
# leer ese contacto y la tarea mostraba un genérico "Contacto": nunca sabías
# de quién se trataba. Esto devuelve lo mínimo para trabajar la tarea
# (nombre y medios de contacto) SOLO de los clientes ligados a tareas de tu
# empresa que te asignaron a ti o que tú creaste. No abre nada más.
# La visibilidad completa de la ficha la da la política de
# migracion-tareas-contactos-visibles.sql.
# ═══════════════════════════════════════════════════════════════════════════

_ID_SEGURO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class TareasContactosReq(BaseModel):
    tarea_ids: List[str]


def _tandas(ids: List[str], tam: int = 80) -> List[List[str]]:
    return [ids[i:i + tam] for i in range(0, len(ids), tam)]


def _en(ids: List[str]) -> str:
    return "in.(" + ",".join(f'"{i}"' for i in ids) + ")"


@router.post("/org/tareas/contactos-vinculados")
async def contactos_de_mis_tareas(req: TareasContactosReq, request: Request):
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    ctx = await get_org_context(user_id)
    if not ctx or not ctx.get("org_id"):
        return {"contactos": []}
    org_id = ctx["org_id"]

    ids = list(dict.fromkeys(str(i).strip() for i in (req.tarea_ids or [])))
    ids = [i for i in ids if _ID_SEGURO.match(i)][:500]
    if not ids:
        return {"contactos": []}

    # Solo tareas de MI empresa que me asignaron o que yo creé.
    tareas: List[dict] = []
    for tanda in _tandas(ids):
        tareas += await _sb_get("tareas", {
            "id": _en(tanda), "org_id": f"eq.{org_id}",
            "select": "id,user_id,asignado_a,contacto_id",
        })
    mias = [t for t in tareas if user_id in (t.get("asignado_a"), t.get("user_id"))]
    if not mias:
        return {"contactos": []}

    contacto_ids = {str(t["contacto_id"]) for t in mias if t.get("contacto_id")}
    for tanda in _tandas([str(t["id"]) for t in mias]):
        for v in await _sb_get("tareas_contactos", {
                "tarea_id": _en(tanda), "select": "contacto_id"}):
            if v.get("contacto_id"):
                contacto_ids.add(str(v["contacto_id"]))
    contacto_ids = {c for c in contacto_ids if _ID_SEGURO.match(c)}
    if not contacto_ids:
        return {"contactos": []}

    contactos: List[dict] = []
    for tanda in _tandas(sorted(contacto_ids)):
        contactos += await _sb_get("contactos", {
            "id": _en(tanda),
            "select": "id,nombre,telefono,wa,email,tipo,user_id,org_id",
        })

    # Un vínculo lo puede crear cualquiera del equipo: solo se devuelven
    # clientes que de verdad son de la empresa (por org o por su dueño).
    miembros = {m.get("user_id") for m in await _sb_get("organizacion_miembros", {
        "org_id": f"eq.{org_id}", "select": "user_id"})}
    salida = []
    for c in contactos:
        if c.get("org_id") != org_id and c.get("user_id") not in miembros:
            continue
        salida.append({k: c.get(k) for k in ("id", "nombre", "telefono", "wa", "email", "tipo")})
    return {"contactos": salida}



# ═══════════════════════════════════════════════════════════════════════════
# BORRAR UNA TAREA
# Las tareas son del equipo (cualquiera las ve y las edita), pero la política
# de RLS de DELETE en `tareas` solo deja borrar a quien la creó. Cuando otro
# miembro la borraba desde el navegador, Postgres no borraba nada y aun así
# respondía 200: la tarea desaparecía de la pantalla y "revivía" al recargar.
# Aquí se decide el permiso en Python, se borra con la service key y se
# COMPRUEBA que ya no exista antes de contestar que sí.
# Pueden borrar: quien la creó, a quien se le asignó y el owner/admin.
# ═══════════════════════════════════════════════════════════════════════════

@router.delete("/org/tareas/{tarea_id}")
async def borrar_tarea(tarea_id: str, request: Request):
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    if not _ID_SEGURO.match(tarea_id or ""):
        raise HTTPException(status_code=404, detail="Esa tarea no existe.")

    filas = await _sb_get("tareas", {
        "id": f"eq.{tarea_id}", "select": "id,user_id,org_id,asignado_a", "limit": "1"})
    if not filas:
        # Ya no existe: para quien la quería borrar, eso es éxito.
        return {"ok": True, "ya_no_existia": True}
    t = filas[0]

    permitido = t.get("user_id") == user_id
    if not permitido:
        ctx = await get_org_context(user_id)
        misma_org = bool(ctx and ctx.get("activo") and t.get("org_id")
                         and t.get("org_id") == ctx.get("org_id"))
        permitido = misma_org and (
            t.get("asignado_a") == user_id or ctx.get("rol_org") in ("owner", "admin"))
    if not permitido:
        raise HTTPException(
            status_code=403,
            detail="Solo pueden borrar esta tarea quien la creó, la persona a quien se le "
                   "asignó o el administrador de la cuenta. Puedes marcarla como completada.")

    try:
        await delete_rows("tareas", {"id": f"eq.{tarea_id}"}, timeout=10)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=500, detail="No se pudo borrar la tarea. Intenta de nuevo.") from exc

    if await _sb_get("tareas", {"id": f"eq.{tarea_id}", "select": "id", "limit": "1"}):
        raise HTTPException(status_code=500, detail="La tarea no se borró. Intenta de nuevo.")
    return {"ok": True}


# ═══════════════════════════════════════════════════════════════════════════
# CAMBIAR LA ETAPA / PROBABILIDAD DE UN CLIENTE
# En empresas, el pipeline muestra también los clientes de los compañeros
# (permiso "ver contactos del equipo", prendido por defecto) y se pueden
# arrastrar de columna o cambiar de etapa desde la ficha. Pero la política
# de RLS de UPDATE en `contactos` solo deja escribir al dueño: si el cliente
# era de otro, Postgres no actualizaba nada y aun así respondía 200. La
# pantalla mostraba "Etapa: Descartado" y al recargar volvía a la anterior.
# El navegador intenta primero directo (dueño) y, si no se actualizó ninguna
# fila, cae aquí. Solo se tocan estatus y probabilidad, y se COMPRUEBA que
# hayan quedado guardados antes de responder.
# ═══════════════════════════════════════════════════════════════════════════

_PROBABILIDADES = {"baja", "media", "alta"}


async def _contacto_editable(contacto_id: str, user_id: str, detalle_403: str) -> dict:
    """El cliente, si quien pide puede editarlo: su creador, el agente
    asignado, un owner/admin de la empresa o un compañero con el permiso
    "ver contactos del equipo". Si no, 404/403."""
    filas = await _sb_get("contactos", {
        "id": f"eq.{contacto_id}", "select": "id,user_id,org_id,asignado_a", "limit": "1"})
    if not filas:
        raise HTTPException(status_code=404, detail="Ese cliente ya no existe.")
    c = filas[0]

    permitido = c.get("user_id") == user_id
    if not permitido:
        ctx = await get_org_context(user_id)
        if ctx and ctx.get("activo") and ctx.get("org_id"):
            misma_org = c.get("org_id") == ctx["org_id"]
            if not misma_org and not c.get("org_id") and c.get("user_id"):
                # Contactos viejos sin org: cuentan si su dueño es del equipo.
                misma_org = bool(await _sb_get("organizacion_miembros", {
                    "org_id": f"eq.{ctx['org_id']}", "user_id": f"eq.{c['user_id']}",
                    "select": "user_id", "limit": "1"}))
            permitido = misma_org and (
                c.get("asignado_a") == user_id
                or ctx.get("rol_org") in ("owner", "admin")
                or permiso_efectivo(ctx, "ver_contactos_equipo"))
    if not permitido:
        raise HTTPException(status_code=403, detail=detalle_403)
    return c


@router.patch("/org/contactos/{contacto_id}/etapa")
async def cambiar_etapa_contacto(contacto_id: str, request: Request):
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    if not _ID_SEGURO.match(contacto_id or ""):
        raise HTTPException(status_code=404, detail="Ese cliente no existe.")
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Solicitud inválida.")

    cambios: Dict[str, Any] = {}
    if "estatus" in body:
        v = body.get("estatus")
        v = str(v).strip().lower()[:40] if v not in (None, "") else None
        cambios["estatus"] = v
    if "probabilidad" in body:
        v = body.get("probabilidad")
        v = str(v).strip().lower() if v not in (None, "") else None
        if v is not None and v not in _PROBABILIDADES:
            raise HTTPException(status_code=400, detail="Probabilidad no válida.")
        cambios["probabilidad"] = v
    if not cambios:
        raise HTTPException(status_code=400, detail="No hay nada que cambiar.")

    await _contacto_editable(contacto_id, user_id,
                             "No tienes permiso para cambiar la etapa de este cliente.")

    cambios["updated_at"] = datetime.now(timezone.utc).isoformat()
    await _sb_patch("contactos", {"id": f"eq.{contacto_id}"}, cambios)

    campos = ",".join(k for k in cambios if k != "updated_at")
    despues = await _sb_get("contactos", {"id": f"eq.{contacto_id}", "select": campos, "limit": "1"})
    if not despues or any(despues[0].get(k) != v for k, v in cambios.items() if k != "updated_at"):
        raise HTTPException(status_code=500, detail="No se pudo guardar. Intenta de nuevo.")
    return {"ok": True, **{k: v for k, v in cambios.items() if k != "updated_at"}}


# ═══════════════════════════════════════════════════════════════════════════
# EDITAR UN CLIENTE DE OTRO (formulario "Editar cliente")
# Mismo hueco que la etapa, pero con el formulario completo: la regla de RLS
# de UPDATE solo deja escribir al creador o a un admin, así que el agente
# asignado recibía "new row violates row-level security policy" al guardar
# las notas de un cliente que alguien más dio de alta y le asignó. El
# navegador intenta primero directo y, si no se actualizó ninguna fila, cae
# aquí. Solo se aceptan los campos del formulario y de la ficha: nunca
# user_id (el creador), org_id ni asignado_a.
# ═══════════════════════════════════════════════════════════════════════════

_CAMPOS_TEXTO = {"nombre", "telefono", "wa", "email", "tipo", "sexo", "empresa", "calle",
                 "num_ext", "num_int", "colonia", "cp", "mpio", "notas",
                 "descripcion_privada", "fuente", "estatus"}
_CAMPOS_LISTA = {"etiquetas", "operaciones"}
_MAX_TEXTO_CONTACTO = 20000


def _limpiar_cambios_contacto(body: dict) -> Dict[str, Any]:
    cambios: Dict[str, Any] = {}
    for k, v in body.items():
        if k in _CAMPOS_TEXTO:
            if v is not None and not isinstance(v, str):
                raise HTTPException(status_code=400, detail=f"Valor no válido en {k}.")
            cambios[k] = v[:_MAX_TEXTO_CONTACTO] if isinstance(v, str) else None
        elif k in _CAMPOS_LISTA:
            if not isinstance(v, list) or len(v) > 500:
                raise HTTPException(status_code=400, detail=f"Valor no válido en {k}.")
            cambios[k] = v
        elif k == "es_potencial":
            if not isinstance(v, bool):
                raise HTTPException(status_code=400, detail="Valor no válido en es_potencial.")
            cambios[k] = v
        elif k == "probabilidad":
            v = str(v).strip().lower() if v not in (None, "") else None
            if v is not None and v not in _PROBABILIDADES:
                raise HTTPException(status_code=400, detail="Probabilidad no válida.")
            cambios[k] = v
        # Cualquier otra llave (user_id, org_id, asignado_a, id, updated_at…) se ignora.
    if "estatus" in cambios and cambios["estatus"]:
        cambios["estatus"] = cambios["estatus"].strip().lower()[:40]
    return cambios


@router.patch("/org/contactos/{contacto_id}")
async def editar_contacto(contacto_id: str, request: Request):
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Inicia sesión.")
    if not _ID_SEGURO.match(contacto_id or ""):
        raise HTTPException(status_code=404, detail="Ese cliente no existe.")
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Solicitud inválida.")
    cambios = _limpiar_cambios_contacto(body)
    if not cambios:
        raise HTTPException(status_code=400, detail="No hay nada que cambiar.")

    await _contacto_editable(contacto_id, user_id, "No tienes permiso para editar este cliente.")

    marca = datetime.now(timezone.utc)
    cambios["updated_at"] = marca.isoformat()
    await _sb_patch("contactos", {"id": f"eq.{contacto_id}"}, cambios)

    # Se COMPRUEBA que sí quedó: la marca de tiempo de esta edición está en la fila.
    despues = await _sb_get("contactos", {"id": f"eq.{contacto_id}", "select": "updated_at", "limit": "1"})
    try:
        guardado = datetime.fromisoformat(str(despues[0]["updated_at"]).replace("Z", "+00:00"))
    except Exception:
        guardado = None
    if guardado is None or abs((guardado - marca).total_seconds()) > 1:
        raise HTTPException(status_code=500, detail="No se pudo guardar. Intenta de nuevo.")
    return {"ok": True}

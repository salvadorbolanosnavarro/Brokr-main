"""Convenios: Cecil Max sin cobro en Stripe para socios de una asociación.

La asociación (p. ej. AMPI Morelia) paga a Cecil "por fuera"; sus socios se
registran en su página exclusiva (``ampi-morelia.html``) con el alta normal de
Supabase y, ya con sesión, canjean el código de socio aquí. El resultado es una
fila normal de ``suscripciones`` con ``plan_id = "max"`` y ``status = "active"``
(sin ``stripe_subscription_id``), así que la cuenta queda idéntica a una de
Cecil Max pagada: los mismos permisos, el mismo ``/subscription/status``.

El código de cada convenio vive en una variable de entorno (nunca en el
repositorio ni en la página). Sin variable, el convenio queda cerrado.

Para listar los socios activados (y cobrarle a la asociación):
    select user_id, updated_at from suscripciones
    where plan_nombre = 'Cecil Max · AMPI Morelia' and status = 'active';
"""
from __future__ import annotations

import hmac
import time
from datetime import datetime

import httpx
from fastapi import APIRouter, HTTPException, Request

from core.auth import require_user_id
from core.config import settings
from core.database import get_rows, post_rows
from core.organizations import get_org_id_for_user
from core.subscriptions import ACTIVE_SUBSCRIPTION_STATUSES, find_latest_subscription


router = APIRouter()

CONVENIOS = {
    "ampi-morelia": {
        "nombre": "AMPI Morelia",
        "plan_nombre": "Cecil Max · AMPI Morelia",
        "codigo": "convenio_ampi_morelia_codigo",  # env CONVENIO_AMPI_MORELIA_CODIGO
    },
}


# Freno contra adivinar el código: intentos fallidos por cuenta, por hora.
_FALLOS: dict[str, list[float]] = {}
_MAX_FALLOS_POR_HORA = 8


def _bloqueado(user_id: str) -> bool:
    ahora = time.time()
    recientes = [t for t in _FALLOS.get(user_id, []) if ahora - t < 3600]
    _FALLOS[user_id] = recientes
    return len(recientes) >= _MAX_FALLOS_POR_HORA


def _codigo_valido(convenio: dict, codigo: str) -> bool:
    esperado = (getattr(settings, convenio["codigo"], "") or "").strip()
    if not esperado:
        raise HTTPException(status_code=503, detail="Este convenio todavía no está disponible.")
    recibido = (codigo or "").strip().upper().encode()
    return hmac.compare_digest(recibido, esperado.upper().encode())


@router.post("/convenio/{slug}/activar")
async def convenio_activar(slug: str, request: Request):
    """Activa Cecil Max (sin cobro) a la cuenta en sesión con el código del convenio."""
    convenio = CONVENIOS.get(slug)
    if not convenio:
        raise HTTPException(status_code=404, detail="Convenio no encontrado.")
    user_id = await require_user_id(request, detail="Inicia sesión para activar tu acceso.")
    try:
        body = await request.json()
    except Exception:
        body = {}
    if _bloqueado(user_id):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Intenta de nuevo en una hora.")
    if not _codigo_valido(convenio, str((body or {}).get("codigo", ""))):
        _FALLOS.setdefault(user_id, []).append(time.time())
        raise HTTPException(status_code=403, detail="El código de socio no es válido.")

    users = await get_rows("usuarios", {"id": f"eq.{user_id}", "select": "id,activo", "limit": "1"}, timeout=8)
    if not users or users[0].get("activo") is False:
        raise HTTPException(status_code=403, detail="Esta cuenta está desactivada.")

    org_id = await get_org_id_for_user(user_id)
    try:
        actual = await find_latest_subscription(user_id, org_id, timeout=8)
    except httpx.HTTPStatusError:
        actual = None
    if actual and actual.get("status") in ACTIVE_SUBSCRIPTION_STATUSES:
        if actual.get("plan_nombre") == convenio["plan_nombre"]:
            return {"ok": True, "plan": convenio["plan_nombre"], "ya_activo": True}
        if actual.get("stripe_subscription_id") and actual.get("status") == "active":
            # Ya paga Max con tarjeta: no se toca su cobro desde aquí.
            return {"ok": True, "plan": actual.get("plan_nombre"), "ya_activo": True, "pago_propio": True}

    row = {
        "user_id": user_id,
        "org_id": org_id,
        "plan_id": "max",
        "plan_nombre": convenio["plan_nombre"],
        "status": "active",
        "updated_at": datetime.utcnow().isoformat(),
    }
    try:
        await post_rows("suscripciones", row, prefer="return=minimal", timeout=10)
    except httpx.HTTPStatusError as exc:
        print(f"[convenio] {slug}: no se pudo activar {user_id}: {exc}")
        raise HTTPException(status_code=502, detail="No pudimos activar tu acceso. Intenta de nuevo.") from exc
    print(f"[convenio] {slug}: Cecil Max activado para {user_id}")
    return {"ok": True, "plan": convenio["plan_nombre"], "ya_activo": False}

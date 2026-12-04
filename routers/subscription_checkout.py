from core.side_effects import require_staging_stripe_key
import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core.auth import get_user_id_from_token
from core.config import settings
from core.database import get_rows
from core.paises import datos_pais, pais_de_usuario
from core.redirects import checkout_redirect
from core.stripe import (
    PROMO_CODE_AMPI,
    STRIPE_PRICE_AMPI,
    STRIPE_PRICE_PRO,
    STRIPE_PRICE_PRO_USD,
    STRIPE_SECRET_KEY,
    get_or_create_stripe_customer,
    stripe_headers,
)
from core.marca_documentos import rebrand as _marca_texto, correo as _marca_correo, url_app as _marca_url


router = APIRouter()
SUPABASE_URL = settings.supabase_url
SUPABASE_KEY = settings.supabase_anon_key


class CheckoutRequest(BaseModel):
    plan_id: str
    promo_code: str = ""
    success_url: str = ""
    cancel_url: str = ""


@router.post("/subscription/checkout")
async def subscription_checkout(req: CheckoutRequest, request: Request):
    require_staging_stripe_key()
    if not STRIPE_SECRET_KEY:
        raise HTTPException(status_code=500, detail="Stripe no configurado en el servidor.")

    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="No autenticado.")

    plan_map = {"max": STRIPE_PRICE_PRO, "ampi": STRIPE_PRICE_AMPI}
    if req.plan_id not in plan_map:
        raise HTTPException(status_code=400, detail="Plan inválido.")
    price_id = plan_map[req.plan_id]
    # Fuera de México Broquer Max se cobra en dólares con su propio precio de
    # Stripe. Sin ese precio no se cobra en pesos a escondidas: el landing y
    # el contrato de esos países dicen USD.
    pais = await pais_de_usuario(user_id)
    if req.plan_id == "max" and datos_pais(pais)["cobro_moneda"] == "usd":
        price_id = STRIPE_PRICE_PRO_USD
        if not price_id:
            raise HTTPException(status_code=503, detail="El cobro en dólares todavía no está disponible. Escríbenos a soporte.")
    if req.plan_id == "ampi" and pais != "MX":
        raise HTTPException(status_code=400, detail="El plan AMPI solo está disponible en México.")
    if not price_id:
        raise HTTPException(status_code=500, detail=f"Precio Stripe no configurado para el plan '{req.plan_id}'.")

    if req.plan_id == "ampi":
        if req.promo_code.strip().lower() != PROMO_CODE_AMPI.lower():
            raise HTTPException(status_code=400, detail="Código promocional inválido para el plan AMPI.")

    auth_tok = request.headers.get("Authorization", "")[7:]
    async with httpx.AsyncClient(timeout=10) as client:
        r_user = await client.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {auth_tok}"},
        )
    if r_user.status_code != 200:
        raise HTTPException(status_code=401, detail="No se pudo verificar el usuario.")
    email = r_user.json().get("email", "")

    try:
        filas_nombre = await get_rows(
            "usuarios",
            {"id": f"eq.{user_id}", "select": "nombre"},
            timeout=8,
        )
    except httpx.HTTPStatusError:
        filas_nombre = []
    nombre = (filas_nombre[0] if filas_nombre else {}).get("nombre", email)

    customer_id = await get_or_create_stripe_customer(user_id, email, nombre)

    # Return URLs are server-trusted; the browser Origin header is not an
    # authorization input and arbitrary caller-provided domains are rejected.
    default_base = _marca_url(settings.frontend_url or settings.app_url)
    success_url = checkout_redirect(
        req.success_url,
        default_base=default_base,
        default_path="index.html?suscripcion=ok",
    )
    cancel_url = checkout_redirect(
        req.cancel_url,
        default_base=default_base,
        default_path="index.html?suscripcion=cancelada",
    )

    data = {
        "mode": "subscription",
        "customer": customer_id,
        "line_items[0][price]": price_id,
        "line_items[0][quantity]": "1",
        "success_url": success_url,
        "cancel_url": cancel_url,
        "metadata[user_id]": user_id,
        "metadata[plan_id]": req.plan_id,
        "metadata[pais]": pais,
        "allow_promotion_codes": "true",
        "locale": "es",
    }

    async with httpx.AsyncClient(timeout=15) as client:
        r_cs = await client.post(
            "https://api.stripe.com/v1/checkout/sessions",
            headers=stripe_headers(),
            data=data,
        )
    if r_cs.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail=f"Stripe checkout session: {r_cs.text}")

    session = r_cs.json()
    return {"ok": True, "checkout_url": session.get("url"), "session_id": session.get("id")}

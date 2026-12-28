"""Canonical Broquer runtime configuration.

This module is the single source of truth for environment variable names and
security-sensitive fallback policy. Domain modules should import settings from
here rather than reading environment variables directly.
"""
from __future__ import annotations

from dataclasses import dataclass
import os


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "si", "sí", "on"}


def _env_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


def _env_nonnegative_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def _env_nonnegative_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(0.0, float(raw))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    supabase_anon_key: str
    supabase_service_key: str
    app_url: str
    api_base_url: str
    anthropic_api_key: str
    anthropic_base: str
    groq_api_key: str
    groq_base: str
    gemini_api_key: str
    gemini_image_model: str
    gemini_vision_model: str
    easybroker_api_key: str
    apify_api_key: str
    google_places_key: str
    banxico_token: str
    banxico_series_udis: str
    banxico_series_inpc: str
    legacy_main_frontend_url: str
    legacy_main_fb_app_id: str
    legacy_main_fb_app_secret: str
    resend_api_key: str
    resend_from: str
    resend_reply_to: str
    alertas_email: str
    correo_relay_from: str
    correo_secret: str
    correo_webhook_token: str
    stripe_secret_key: str
    monthly_price_mxn: float
    wa_plantilla_otp: str
    meta_app_id: str
    meta_app_secret: str
    meta_login_config_id: str
    meta_graph_version: str
    wa_register_pin: str
    frontend_url: str
    ai_require_session: bool
    reminders_enabled: bool
    eb_revision_orgs: str
    eb_revision_desde: str
    eb_revision_registrar: bool
    buscador_propiedades_enabled: bool
    hourly_anonymous_limit: int
    hourly_user_limit: int
    apns_key_p8: str
    apns_key_id: str
    apns_team_id: str
    apns_bundle_id: str
    apns_env: str
    wa2_model: str
    wa2_meta_app_id: str
    wa2_meta_app_secret: str
    wa2_verify_token: str
    wa2_app_secret: str
    wa2_register_pin: str
    wa2_webhook_url: str
    wa2_broquer_api_base: str
    wa2_zone_default: str
    wa2_debounce_seconds: int
    wa2_campaign_limit: int
    wa2_media_bucket: str
    wa2_ai_limit: int
    firmame_api_key: str
    firmame_base_url: str
    # Sitios web con dominio propio (Cloudflare for SaaS, ver routers/sitios.py
    # y cloudflare/sitios-worker.js). Vacíos = la pantalla de dominio explica
    # qué falta y el sitio sigue visible en su dirección de prueba.
    cloudflare_api_token: str = ""
    cloudflare_zone_id: str = ""
    sitios_cname_destino: str = "sitios.broquer.app"
    sitios_worker_clave: str = ""
    # Cifrado de los tokens de Meta de WhatsApp (wa2_numeros y wac_numbers).
    # Vacía = los tokens se guardan como hoy, sin cifrar (nada se rompe).
    wa_token_enc_key: str = ""
    # "cifrar" / "descifrar": al arrancar, convierte los tokens ya guardados.
    # Vacía = no hace nada. Se quita de Railway después de usarla.
    wa_tokens_accion: str = ""
    # CORS: "observar" (default, acepta todo y anota los orígenes que no están
    # en la lista) o "estricto" (solo la lista). Ver core/cors.py.
    cors_modo: str = "observar"
    cors_origenes_extra: str = ""
    cecil_ui_enabled: bool = False
    cecil_ui_user_ids: str = ""
    # Lanzamiento de Cecil (ambos apagados por defecto; requieren CECIL_UI_ENABLED):
    # CECIL_UI_TODOS abre Cecil a todas las cuentas, no solo a CECIL_UI_USER_IDS.
    # CECIL_MUDANZA lleva a cada cuenta elegible de broquer.app a cecilapp.co
    # con su sesión (ui/cecil-rollout.js → ui/cecil-llegada.js).
    cecil_ui_todos: bool = False
    cecil_mudanza: bool = False
    # API, MCP y Zapier de Cecil (paquete cecil_api/). Apagada por defecto.
    # La usan las cuentas de CECIL_UI_USER_IDS y los miembros activos de las
    # empresas de esas cuentas. CECIL_API_URL es la dirección pública.
    cecil_api_activa: bool = False
    cecil_api_url: str = "https://api.cecilapp.co"
    cecil_api_secreto: str = ""
    # Empresas (organizaciones.id, separadas por coma) cuyos miembros activos
    # pueden usar la API y el MCP aunque su dueño no esté en CECIL_UI_USER_IDS.
    cecil_api_org_ids: str = ""
    # Convenio AMPI Morelia: código de socio que activa Cecil Max sin cobro.
    convenio_ampi_morelia_codigo: str = ""
    acm_recoleccion_enabled: bool = False
    sin_trabajos_fondo: bool = False
    acm_recoleccion_hora: int = 3

    @classmethod
    def from_env(cls) -> "Settings":
        supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
        supabase_anon_key = (
            os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
            or os.getenv("SUPABASE_ANON_KEY", "")
            or os.getenv("SUPABASE_KEY", "")
        )
        supabase_service_key = os.getenv("SUPABASE_SERVICE_KEY", "")
        wa2_meta_app_secret = os.getenv("META_APP_SECRET", "")

        return cls(
            cecil_ui_enabled=_env_bool("CECIL_UI_ENABLED"),
            cecil_ui_user_ids=os.getenv("CECIL_UI_USER_IDS", ""),
            cecil_ui_todos=_env_bool("CECIL_UI_TODOS"),
            cecil_mudanza=_env_bool("CECIL_MUDANZA"),
            cecil_api_activa=_env_bool("CECIL_API_ACTIVA"),
            cecil_api_url=os.getenv("CECIL_API_URL", "https://api.cecilapp.co").strip().rstrip("/"),
            cecil_api_secreto=os.getenv("CECIL_API_SECRETO", "").strip(),
            cecil_api_org_ids=os.getenv("CECIL_API_ORG_IDS", "").strip(),
            convenio_ampi_morelia_codigo=os.getenv("CONVENIO_AMPI_MORELIA_CODIGO", "").strip(),
            # Recolección nocturna del ACM (routers/acm_datos.py): gasta
            # crédito de búsqueda, Firecrawl e IA, así que viene APAGADA y se
            # enciende en UNA sola instancia. Hora local (0-23) de la corrida.
            acm_recoleccion_enabled=_env_bool("ACM_RECOLECCION_ACTIVA", default=False),
            sin_trabajos_fondo=_env_bool("BROQUER_SIN_TRABAJOS_FONDO"),
            acm_recoleccion_hora=min(23, _env_nonnegative_int("ACM_RECOLECCION_HORA", 3)),
            supabase_url=supabase_url,
            supabase_anon_key=supabase_anon_key,
            supabase_service_key=supabase_service_key,
            app_url=os.getenv("APP_URL", "https://broquer.app").rstrip("/"),
            api_base_url=os.getenv("API_BASE_URL", "https://api.broquer.app").rstrip("/"),
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
            anthropic_base=os.getenv("ANTHROPIC_BASE", "https://api.anthropic.com/v1").rstrip("/"),
            groq_api_key=os.getenv("GROQ_API_KEY", ""),
            groq_base=os.getenv("GROQ_BASE", "https://api.groq.com/openai/v1").rstrip("/"),
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
            gemini_image_model=os.getenv("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image-preview"),
            gemini_vision_model=os.getenv("GEMINI_VISION_MODEL", "gemini-2.5-flash"),
            easybroker_api_key=os.getenv("EB_API_KEY", ""),
            apify_api_key=os.getenv("APIFY_API_KEY", ""),
            google_places_key=os.getenv("GOOGLE_PLACES_KEY", ""),
            banxico_token=(os.getenv("BANXICO_TOKEN", "").strip().strip('"').strip("'")),
            banxico_series_udis=os.getenv("BANXICO_SERIE_UDIS", "SP68257"),
            banxico_series_inpc=os.getenv("BANXICO_SERIE_INPC", "SP74625"),
            legacy_main_frontend_url=os.getenv("FRONTEND_URL", "https://app.navarroai.com.mx"),
            legacy_main_fb_app_id=os.getenv("FB_APP_ID", ""),
            legacy_main_fb_app_secret=os.getenv("FB_APP_SECRET", ""),
            resend_api_key=os.getenv("RESEND_API_KEY", ""),
            resend_from=os.getenv("RESEND_FROM", "Broquer <hola@broquer.app>"),
            resend_reply_to=os.getenv("RESEND_REPLY_TO", "").strip(),
            alertas_email=os.getenv("ALERTAS_EMAIL", "").strip(),
            correo_relay_from=os.getenv("CORREO_RELAY_FROM", "correo@broquer.app"),
            correo_secret=os.getenv("CORREO_SECRET", ""),
            correo_webhook_token=os.getenv("CORREO_WEBHOOK_TOKEN", "").strip(),
            stripe_secret_key=os.getenv("STRIPE_SECRET_KEY", "").strip(),
            monthly_price_mxn=_env_nonnegative_float("PRECIO_MENSUAL_MXN", 499.0),
            wa_plantilla_otp=os.getenv("WA_PLANTILLA_OTP", ""),
            meta_app_id=os.getenv("META_APP_ID", "") or os.getenv("FB_APP_ID", ""),
            meta_app_secret=(os.getenv("META_APP_SECRET", "") or os.getenv("WA_APP_SECRET", "") or os.getenv("FB_APP_SECRET", "")),
            meta_login_config_id=(os.getenv("META_LOGIN_CONFIG_ID", "") or os.getenv("WA_EMBEDDED_SIGNUP_CONFIG_ID", "")),
            meta_graph_version=os.getenv("META_GRAPH_VERSION", "v23.0"),
            wa_register_pin=os.getenv("WA_REGISTER_PIN", "").strip(),
            frontend_url=os.getenv("FRONTEND_URL", "https://broquer.app").rstrip("/"),
            # Security default: endpoints that can spend API money require an
            # authenticated session unless an operator explicitly opts out.
            ai_require_session=_env_bool("EXIGIR_SESION_IA", default=True),
            # El ciclo de recordatorios manda push reales y marca filas como
            # enviadas. Debe correr en UNA sola instancia: cualquier entorno
            # espejo (staging, preview) tiene que apagarlo explícitamente.
            reminders_enabled=_env_bool("RECORDATORIOS_ACTIVOS", default=True),
            # Revisión horaria de EasyBroker (routers/buzon_easybroker.py):
            # apagada mientras no se listen organizaciones y fecha de inicio.
            eb_revision_orgs=os.getenv("EB_REVISION_ORGS", ""),
            eb_revision_desde=os.getenv("EB_REVISION_DESDE", "").strip(),
            # En falso sólo reporta en el log lo que registraría.
            eb_revision_registrar=_env_bool("EB_REVISION_REGISTRAR", default=False),
            # El ciclo del Buscador de propiedades raspa portales con
            # crédito de Firecrawl. Debe correr en UNA sola instancia igual
            # que los recordatorios: cualquier entorno espejo (staging,
            # preview) tiene que apagarlo explícitamente.
            buscador_propiedades_enabled=_env_bool("BUSCADOR_PROPIEDADES_ACTIVO", default=True),
            hourly_anonymous_limit=_env_positive_int("TOPE_HORA_ANONIMO", 40),
            hourly_user_limit=_env_positive_int("TOPE_HORA_USUARIO", 400),
            apns_key_p8=os.getenv("APNS_KEY_P8", "").replace("\\n", "\n").strip(),
            apns_key_id=os.getenv("APNS_KEY_ID", "").strip(),
            apns_team_id=os.getenv("APNS_TEAM_ID", "").strip(),
            apns_bundle_id=os.getenv("APNS_BUNDLE_ID", "com.broquer.app").strip(),
            apns_env=os.getenv("APNS_ENV", "prod").strip().lower(),
            wa2_model=os.getenv("WA2_MODEL", "claude-sonnet-4-6"),
            wa2_meta_app_id=os.getenv("META_APP_ID", "1709238933850389"),
            wa2_meta_app_secret=wa2_meta_app_secret,
            wa2_verify_token=os.getenv("WA2_VERIFY_TOKEN", "").strip(),
            wa2_app_secret=os.getenv("WA_APP_SECRET", "") or wa2_meta_app_secret,
            wa2_register_pin=os.getenv("WA_REGISTER_PIN", "").strip(),
            wa2_webhook_url=os.getenv("WA2_WEBHOOK_URL", "https://api.broquer.app/whatsapp2/webhook"),
            wa2_broquer_api_base=os.getenv("BROQUER_API_BASE", "https://api.broquer.app").rstrip("/"),
            wa2_zone_default=os.getenv("WA2_ZONA_DEFAULT", "America/Mexico_City"),
            wa2_debounce_seconds=_env_nonnegative_int("WA2_DEBOUNCE_SEG", 8),
            wa2_campaign_limit=_env_positive_int("WA2_CAMPANA_TOPE", 250),
            wa2_media_bucket=os.getenv("WA_MEDIA_BUCKET", "wa-media"),
            wa2_ai_limit=_env_positive_int("WA2_TOPE_IA", 25),
            # PSC (Proveedor de Servicios de Certificación) para la constancia
            # de conservación NOM-151. Vacío = el sello NOM-151 queda apagado
            # y la firma electrónica reforzada sigue funcionando igual.
            cloudflare_api_token=os.getenv("CLOUDFLARE_API_TOKEN", "").strip(),
            cloudflare_zone_id=os.getenv("CLOUDFLARE_ZONE_ID", "").strip(),
            sitios_cname_destino=os.getenv("SITIOS_CNAME_DESTINO", "sitios.broquer.app").strip(),
            sitios_worker_clave=os.getenv("SITIOS_WORKER_CLAVE", "").strip(),
            wa_token_enc_key=os.getenv("WA_TOKEN_ENC_KEY", "").strip(),
            wa_tokens_accion=os.getenv("WA_TOKENS_ACCION", "").strip().lower(),
            cors_modo=os.getenv("CORS_MODO", "observar").strip().lower() or "observar",
            cors_origenes_extra=os.getenv("CORS_ORIGENES_EXTRA", "").strip(),
            firmame_api_key=os.getenv("FIRMAME_API_KEY", "").strip(),
            firmame_base_url=os.getenv(
                "FIRMAME_BASE_URL",
                "https://sandbox.firmame.mx/api/v1" if _env_bool("FIRMAME_SANDBOX", default=True)
                else "https://api.firmame.mx/api/v1",
            ).rstrip("/"),
        )

    def require_supabase_public(self) -> None:
        if not self.supabase_url or not self.supabase_anon_key:
            raise RuntimeError("Supabase public configuration is incomplete")

    def require_supabase_service(self) -> None:
        self.require_supabase_public()
        if not self.supabase_service_key:
            raise RuntimeError("SUPABASE_SERVICE_KEY is required for privileged operations")

    def require_cecil_api_secret(self) -> str:
        secret = self.cecil_api_secreto or self.supabase_service_key
        if not secret:
            raise RuntimeError("CECIL_API_SECRETO or SUPABASE_SERVICE_KEY is required for Cecil OAuth")
        return secret

    def require_correo_secret(self) -> str:
        secret = self.correo_secret or self.supabase_service_key
        if not secret:
            raise RuntimeError("CORREO_SECRET or SUPABASE_SERVICE_KEY is required for email credential encryption")
        return secret


settings = Settings.from_env()

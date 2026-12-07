"""
config/settings.py
-------------------
Configuración principal de Django para Simbionte Backend v1.0.

Arquitectura Multi-Frontend:
  - /frontend        → App Principal (Next.js)       | localhost:3000
  - /frontend-sandbox → Landing Page + Demo          | localhost:3001
  - /frontend-admin  → Panel Interno Simbionte       | localhost:3002

Base de datos objetivo: PostgreSQL (vía Docker en desarrollo, Railway en producción).
Autenticación: JWT via djangorestframework-simplejwt.
CORS configurado para los 3 frontends.

Variables de entorno requeridas (ver .env.example):
  SECRET_KEY, DATABASE_URL, DEBUG, ALLOWED_HOSTS,
  FRONTEND_URLS, CSRF_TRUSTED_ORIGINS, CORS_ALLOW_ALL_ORIGINS
"""

import logging
import os
import socket
import sys
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import dj_database_url
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Rutas base
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Seguridad y entorno
# ---------------------------------------------------------------------------

_INSECURE_DEV_SECRET_KEY = "django-insecure-!!cambiar-en-produccion!!-simbionte-v1"
DEBUG = os.environ.get("DEBUG", "False") == "True"
_IS_TESTING = "test" in sys.argv or "pytest" in sys.modules


def _resolve_secret_key(
    raw_secret: str | None,
    *,
    debug: bool,
    is_testing: bool,
    argv: list[str] | tuple[str, ...],
) -> str:
    """
    Exige SECRET_KEY criptográficamente fuerte cuando DEBUG=False (fail-closed),
    permitiendo fallback controlado únicamente en DEBUG, tests o collectstatic.
    """
    candidate = (raw_secret or "").strip()
    is_collectstatic = "collectstatic" in argv
    if not debug and not is_testing and not is_collectstatic:
        if not candidate or len(candidate) < 50 or candidate.startswith("django-insecure-"):
            raise ImproperlyConfigured(
                "SECRET_KEY debe configurarse con >= 50 caracteres y sin prefijo 'django-insecure-' cuando DEBUG=False."
            )
    return candidate or _INSECURE_DEV_SECRET_KEY


SECRET_KEY = _resolve_secret_key(
    os.environ.get("SECRET_KEY"),
    debug=DEBUG,
    is_testing=_IS_TESTING,
    argv=sys.argv,
)

ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",") if h.strip()]

# ---------------------------------------------------------------------------
# Modelo de usuario personalizado — CRÍTICO: debe declararse antes de
# cualquier migración. Cambia el modelo AUTH de Django al CustomUser.
# ---------------------------------------------------------------------------

AUTH_USER_MODEL = "users.CustomUser"

# ---------------------------------------------------------------------------
# Aplicaciones instaladas
# ---------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # --- Third-party ---
    "rest_framework",
    "rest_framework.authtoken",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",  # Para blacklisting de tokens en logout
    "corsheaders",
    "dj_rest_auth",
    "django.contrib.sites",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "dj_rest_auth.registration",
    # --- Aplicaciones locales de Simbionte ---
    "users",              # Gestión de usuarios, autenticación y restaurantes (Tenants)
    "finance",            # Facturas, inventario, labor costs y control financiero
    "ai_core",            # Motor analítico y agente CFO con IA
    "pos_integrations",   # Integraciones de Sistemas POS / TPV (Ágora, Redsys, Square)
    "billing",            # Cuota Fair Use, consumo por plan y upselling (Ticket 2.2)
]

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

MIDDLEWARE = [
    # CORS debe ser el PRIMER middleware para capturar todas las peticiones
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Base de datos — PostgreSQL Ready
#
# En DESARROLLO: usa docker-compose.yml para levantar PostgreSQL local.
#   DATABASE_URL=postgresql://simbionte:simbionte_pass@localhost:5432/simbionte_db
#
# En PRODUCCIÓN (Railway): DATABASE_URL se inyecta automáticamente como
#   variable de entorno por Railway al conectar el servicio PostgreSQL.
#
# Fallback a SQLite SOLO si DATABASE_URL no está definida (entorno sin Docker).
# ---------------------------------------------------------------------------

DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=0,           # Desactivar conexiones persistentes en serverless (Railway) para evitar bloqueo de pool
        conn_health_checks=True,  # Verificar salud de conexión antes de usar
    )
}

# ---------------------------------------------------------------------------
# Caché — Multi-worker Redis / Fallback LocMemCache
# ---------------------------------------------------------------------------

REDIS_URL = os.environ.get("REDIS_URL", "").strip()
_settings_logger = logging.getLogger("django")
_LOOPBACK_REDIS_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_ALLOWED_REDIS_SCHEMES = frozenset({"redis", "rediss", "unix"})


def _redact_endpoint_url(url: str, *, invalid_placeholder: str = "<invalid-url>") -> str:
    """Elimina credenciales y query strings de una URL antes de escribir en logs."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
    except ValueError:
        return invalid_placeholder

    scheme = (parsed.scheme or "redis").lower()
    path = parsed.path or ""
    if scheme == "unix":
        return f"unix://{path}"
    if scheme in {"memory", "filesystem"} and not parsed.hostname:
        return f"{scheme}://{path}"

    host = parsed.hostname
    if not host:
        return invalid_placeholder

    netloc_host = f"[{host}]" if ":" in host else host
    try:
        port = parsed.port
    except ValueError:
        port = None

    port_suffix = f":{port}" if port is not None and 1 <= port <= 65535 else ""
    has_credentials = (
        parsed.username is not None
        or parsed.password is not None
        or "@" in parsed.netloc
    )
    userinfo = "***@" if has_credentials else ""
    return f"{scheme}://{userinfo}{netloc_host}{port_suffix}{path}"


def _redact_redis_url(redis_url: str) -> str:
    """Elimina credenciales y query strings de REDIS_URL antes de escribir en logs."""
    return _redact_endpoint_url(redis_url, invalid_placeholder="<invalid-redis-url>")


def _is_loopback_redis_url(redis_url: str) -> bool:
    """Detecta si REDIS_URL apunta a una dirección loopback local."""
    if not redis_url:
        return False
    try:
        parsed = urlparse(redis_url.strip())
        host = (parsed.hostname or "").strip().lower()
        return host in _LOOPBACK_REDIS_HOSTS
    except (OSError, ValueError):
        return False


def _is_redis_tcp_reachable(redis_url: str, timeout: float = 0.25) -> bool:
    """Verifica con un handshake TCP rápido si el endpoint Redis responde."""
    if not redis_url:
        return False
    try:
        parsed = urlparse(redis_url.strip())
        host = parsed.hostname
        if not host:
            return False
        port = parsed.port if parsed.port is not None else 6379
        if port <= 0 or port > 65535:
            return False
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def _build_caches(redis_url: str, is_testing: bool = False) -> dict[str, dict[str, Any]]:
    """
    Configura RedisCache compartido entre workers si REDIS_URL está definido
    y no estamos ejecutando la suite de tests automatizada (donde LocMemCache
    aísla los throttles y retos WebAuthn sin requerir demonio Redis activo).
    Si REDIS_URL apunta a loopback (localhost/127.0.0.1/::1) y el puerto no
    responde, o si tiene un esquema/puerto inválido, degrada de forma segura a
    LocMemCache para evitar errores HTTP 500.
    Incluye siempre el alias 'throttle_fallback' (LocMemCache) para rate-limiting
    resiliente ante caídas transitorias de Redis.
    """
    throttle_fallback: dict[str, Any] = {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "simbionte-throttle-fallback",
    }
    cleaned_url = (redis_url or "").strip()
    if cleaned_url and not is_testing:
        try:
            parsed = urlparse(cleaned_url)
            scheme = (parsed.scheme or "").lower()
            port = parsed.port
            has_valid_endpoint = (
                bool(parsed.hostname) if scheme in {"redis", "rediss"} else bool(parsed.path)
            )
            valid_port = port is None or (1 <= port <= 65535)
            is_valid_redis_url = (
                scheme in _ALLOWED_REDIS_SCHEMES and has_valid_endpoint and valid_port
            )
        except ValueError:
            is_valid_redis_url = False

        if not is_valid_redis_url:
            _settings_logger.error(
                "[Settings] REDIS_URL inválido o esquema no soportado (%s). "
                "Activando fallback LocMemCache en 'default' para prevenir HTTP 500.",
                _redact_redis_url(cleaned_url),
            )
        elif _is_loopback_redis_url(cleaned_url) and not _is_redis_tcp_reachable(cleaned_url):
            _settings_logger.error(
                "[Settings] REDIS_URL apunta a loopback inaccesible (%s). "
                "Activando fallback LocMemCache en 'default' para prevenir HTTP 500.",
                _redact_redis_url(cleaned_url),
            )
        else:
            return {
                "default": {
                    "BACKEND": "django.core.cache.backends.redis.RedisCache",
                    "LOCATION": cleaned_url,
                    "KEY_PREFIX": "simbionte",
                    "OPTIONS": {
                        "socket_connect_timeout": 2,
                        "socket_timeout": 2,
                    },
                },
                "throttle_fallback": throttle_fallback,
            }
    return {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "simbionte-local-cache",
        },
        "throttle_fallback": throttle_fallback,
    }


CACHES = _build_caches(REDIS_URL, is_testing=_IS_TESTING)

# ---------------------------------------------------------------------------
# Validadores de contraseña
# ---------------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Internacionalización
# ---------------------------------------------------------------------------

LANGUAGE_CODE = "es"
TIME_ZONE = "Europe/Madrid"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Archivos estáticos y media
# ---------------------------------------------------------------------------

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

AWS_STORAGE_BUCKET_NAME = os.environ.get("AWS_STORAGE_BUCKET_NAME", "").strip()
AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID", "").strip()
AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip()
AWS_S3_ENDPOINT_URL = os.environ.get("AWS_S3_ENDPOINT_URL", "").strip() or None
AWS_S3_REGION_NAME = os.environ.get("AWS_S3_REGION_NAME", "").strip() or None
AWS_S3_ADDRESSING_STYLE = os.environ.get("AWS_S3_ADDRESSING_STYLE", "virtual").strip() or "virtual"


def _build_storages(
    bucket_name: str = "",
    access_key_id: str = "",
    secret_access_key: str = "",
    endpoint_url: str | None = None,
    region_name: str | None = None,
    addressing_style: str = "virtual",
    is_testing: bool = False,
) -> dict[str, dict[str, Any]]:
    """
    Configura STORAGES['default'] con S3Storage (Railway Bucket / S3 compatible)
    cuando las credenciales del bucket están definidas y no estamos en modo test.
    En caso contrario, degrada de forma segura a FileSystemStorage local.
    """
    staticfiles_storage: dict[str, Any] = {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    }
    cleaned_bucket = (bucket_name or "").strip()
    cleaned_access_key = (access_key_id or "").strip()
    cleaned_secret_key = (secret_access_key or "").strip()
    cleaned_endpoint = (endpoint_url or "").strip()
    cleaned_region = (region_name or "").strip()
    cleaned_addressing_style = (addressing_style or "").strip() or "virtual"

    if not is_testing and cleaned_bucket and cleaned_access_key and cleaned_secret_key:
        s3_options: dict[str, Any] = {
            "bucket_name": cleaned_bucket,
            "access_key": cleaned_access_key,
            "secret_key": cleaned_secret_key,
            "addressing_style": cleaned_addressing_style,
            "default_acl": None,
            "querystring_auth": True,
            "file_overwrite": False,
            "signature_version": "s3v4",
        }
        if cleaned_endpoint:
            s3_options["endpoint_url"] = cleaned_endpoint
        if cleaned_region:
            s3_options["region_name"] = cleaned_region
        return {
            "default": {
                "BACKEND": "storages.backends.s3.S3Storage",
                "OPTIONS": s3_options,
            },
            "staticfiles": staticfiles_storage,
        }

    return {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": staticfiles_storage,
    }


STORAGES = _build_storages(
    AWS_STORAGE_BUCKET_NAME,
    AWS_ACCESS_KEY_ID,
    AWS_SECRET_ACCESS_KEY,
    endpoint_url=AWS_S3_ENDPOINT_URL,
    region_name=AWS_S3_REGION_NAME,
    addressing_style=AWS_S3_ADDRESSING_STYLE,
    is_testing=_IS_TESTING,
)

# ---------------------------------------------------------------------------
# Clave primaria por defecto
# ---------------------------------------------------------------------------

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "users.throttling.ResilientAnonRateThrottle",
        "users.throttling.ResilientUserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "10000/day",
        "user": "100000/day",
        # Rate limiting específico para el webhook público de TPVs (DDoS defense)
        "pos_webhook": "100/min",
        # Rate limiting estricto para Magic Link externo de gestoría y consultas M2M de n8n
        "advisor_magic_link": "10/min",
        "n8n_internal": "120/min",
        "cfo_chat": "15/min",
        "auth_register": "5/min",
        "auth_mutation": "5/min",
        "public_burst": "15/min",
        "billing_checkout": "20/min",
        "invoice_upload": os.environ.get(
            "INVOICE_UPLOAD_THROTTLE_RATE",
            "1000/hour" if _IS_TESTING else "20/hour",
        ),
    },
    # En producción tras proxy inverso (Railway / Cloudflare), fijar DRF_NUM_PROXIES=1 (o 2)
    # para extraer la IP real desde la derecha de X-Forwarded-For y evitar spoofing en throttling.
    "NUM_PROXIES": int(os.environ.get("DRF_NUM_PROXIES", "0") or "0"),
    "EXCEPTION_HANDLER": "users.exceptions.custom_exception_handler",
}

# ---------------------------------------------------------------------------
# Simple JWT — Autenticación con tokens
#
# Configuración de producción:
#   - Tokens de acceso cortos (15 min) para seguridad.
#   - Tokens de refresco largos (30 días) con rotación.
#   - Blacklist activa para invalidar tokens en logout.
# ---------------------------------------------------------------------------

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    "ROTATE_REFRESH_TOKENS": True,       # Genera nuevo refresh token en cada renovación
    "BLACKLIST_AFTER_ROTATION": True,    # Invalida el refresh token anterior
    "UPDATE_LAST_LOGIN": True,           # Actualiza last_login en cada autenticación
    "AUTH_HEADER_TYPES": ("Bearer",),
    "AUTH_TOKEN_CLASSES": ("rest_framework_simplejwt.tokens.AccessToken",),
    "TOKEN_TYPE_CLAIM": "token_type",
    "JTI_CLAIM": "jti",
    # Claim personalizado: incluye el rol de usuario en el token JWT
    # El frontend lo usa para routing condicional sin llamada adicional a la API.
    "TOKEN_OBTAIN_SERIALIZER": "users.serializers.CustomTokenObtainPairSerializer",
}

# ---------------------------------------------------------------------------
# CORS — Multi-Frontend Configuration (CRÍTICO)
#
# Soporta los 3 frontends del ecosistema Simbionte:
#   - localhost:3000 → /frontend (App Principal)
#   - localhost:3001 → /frontend-sandbox (Landing + Demo)
#   - localhost:3002 → /frontend-admin (Panel Interno)
#
# En producción, FRONTEND_URLS se setea como variable de entorno con
# las URLs de Railway/Vercel separadas por coma.
# ---------------------------------------------------------------------------

CORS_ALLOW_CREDENTIALS = True

# CORS_ALLOW_ALL_ORIGINS: solo True en Railway si DEBUG=True. NUNCA en producción real.
CORS_ALLOW_ALL_ORIGINS = os.environ.get("CORS_ALLOW_ALL_ORIGINS", "False") == "True"


def _clean_urls(env_val: str | None) -> list[str]:
    """
    Limpia y normaliza una lista de URLs separadas por comas.
    Elimina trailing slashes y asegura el protocolo correcto.
    """
    if not env_val:
        return []
    result: list[str] = []
    for url in env_val.split(","):
        url = url.strip().rstrip("/")
        if not url:
            continue
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        result.append(url)
    return list(set(result))


# URLs de los 3 frontends (separadas por coma en la variable de entorno)
_DEFAULT_DEV_URLS = "http://localhost:8000,http://localhost:3000,http://localhost:3001,http://localhost:3002,http://localhost:5173" if DEBUG else ""

CORS_ALLOWED_ORIGINS = _clean_urls(
    os.environ.get("FRONTEND_URLS", _DEFAULT_DEV_URLS)
)

CSRF_TRUSTED_ORIGINS = _clean_urls(
    os.environ.get("CSRF_TRUSTED_ORIGINS", _DEFAULT_DEV_URLS)
)

# Unificar ambas listas para no tener inconsistencias
if CORS_ALLOWED_ORIGINS:
    CSRF_TRUSTED_ORIGINS = list(set(CSRF_TRUSTED_ORIGINS + CORS_ALLOWED_ORIGINS))

CORS_ALLOW_HEADERS = [
    "accept",
    "accept-encoding",
    "authorization",
    "content-type",
    "dnt",
    "origin",
    "user-agent",
    "x-advisor-token",    # Token temporal para Portal Externo de Gestoría (Magic Link)
    "x-csrftoken",
    "x-requested-with",
    "x-simbionte-source",  # Header personalizado para identificar el frontend origen
]

CORS_ALLOW_METHODS = [
    "DELETE",
    "GET",
    "OPTIONS",
    "PATCH",
    "POST",
    "PUT",
]

# ---------------------------------------------------------------------------
# Seguridad HTTP — Headers de producción
# ---------------------------------------------------------------------------

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# Activar solo en producción con HTTPS habilitado:
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True
    SECURE_HSTS_SECONDS = 31536000  # 1 año
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "False") == "True"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True


# ---------------------------------------------------------------------------
# Plaid (Open Banking — PSD2)
# ---------------------------------------------------------------------------

PLAID_CLIENT_ID = os.environ.get("PLAID_CLIENT_ID", "")
PLAID_SECRET = os.environ.get("PLAID_SECRET", "")
PLAID_ENV = os.environ.get("PLAID_ENV", "sandbox")
PLAID_ENCRYPTION_KEY = os.environ.get("PLAID_ENCRYPTION_KEY", "")

# Open Banking España (Sprint 1 · Fase 1.3 · Restauración Plaid Link).
BANKING_DEFAULT_PROVIDER = os.environ.get("BANKING_DEFAULT_PROVIDER", "PLAID").strip().upper() or "PLAID"
GOCARDLESS_SECRET_ID = os.environ.get("GOCARDLESS_SECRET_ID", "")
GOCARDLESS_SECRET_KEY = os.environ.get("GOCARDLESS_SECRET_KEY", "")
BANKING_NORMA43_MAX_UPLOAD_BYTES = int(os.environ.get("BANKING_NORMA43_MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))

# ---------------------------------------------------------------------------
# Lemon Squeezy (Merchant of Record)
# ---------------------------------------------------------------------------

LEMON_SQUEEZY_WEBHOOK_SECRET = os.environ.get("LEMON_SQUEEZY_WEBHOOK_SECRET", "")
LEMON_SQUEEZY_API_KEY = os.environ.get("LEMON_SQUEEZY_API_KEY", "")
LEMON_SQUEEZY_STORE_ID = os.environ.get("LEMON_SQUEEZY_STORE_ID", "")
LEMON_SQUEEZY_VARIANT_MAP = {
    "CFO_PRO_MONTHLY_TRIAL": os.environ.get("LEMON_SQUEEZY_VARIANT_MONTHLY_TRIAL", ""),
    "CFO_PRO_MONTHLY_DIRECT": os.environ.get("LEMON_SQUEEZY_VARIANT_MONTHLY_DIRECT", ""),
    "CFO_PRO_SEMIANNUAL_TRIAL": os.environ.get("LEMON_SQUEEZY_VARIANT_SEMIANNUAL_TRIAL", ""),
    "CFO_PRO_SEMIANNUAL_DIRECT": os.environ.get("LEMON_SQUEEZY_VARIANT_SEMIANNUAL_DIRECT", ""),
    "CFO_PRO_ANNUAL_DIRECT": os.environ.get("LEMON_SQUEEZY_VARIANT_ANNUAL_DIRECT", ""),
    "CFO_PRO_ANNUAL_TRIAL": None,  # Prohibido: el ciclo anual cobra siempre desde Día 1
    "OPERACIONES_WAITLIST": os.environ.get("LEMON_SQUEEZY_VARIANT_OPERACIONES", ""),
}

# ---------------------------------------------------------------------------
# Integraciones POS / TPV y Redirección Frontend
# ---------------------------------------------------------------------------

POS_AGORA_WEBHOOK_SECRET = os.environ.get("POS_AGORA_WEBHOOK_SECRET", "")
POS_REDSYS_WEBHOOK_SECRET = (
    os.environ.get("POS_REDSYS_WEBHOOK_SECRET")
    or os.environ.get("REDSYS_WEBHOOK_SECRET", "")
)
REDSYS_WEBHOOK_SECRET = POS_REDSYS_WEBHOOK_SECRET
POS_SQUARE_WEBHOOK_SECRET = os.environ.get("POS_SQUARE_WEBHOOK_SECRET", "")

POSTER_CLIENT_ID = os.environ.get("POSTER_CLIENT_ID", "")
POSTER_CLIENT_SECRET = os.environ.get("POSTER_CLIENT_SECRET", "")
POSTER_REDIRECT_URI = os.environ.get(
    "POSTER_REDIRECT_URI",
    "https://api.simbionte.net/api/v1/pos/poster/callback/",
)
FRONTEND_URL = os.environ.get("FRONTEND_URL", "https://app.simbionte.net").strip().rstrip("/")
FRONTEND_APP_URL = os.environ.get("FRONTEND_APP_URL", FRONTEND_URL).strip().rstrip("/")

# ---------------------------------------------------------------------------
# n8n — Recuperación Baseline 3M (Webhook saliente firmado + consulta M2M)
# ---------------------------------------------------------------------------

N8N_BASELINE_SKIP_WEBHOOK_URL = os.environ.get("N8N_BASELINE_SKIP_WEBHOOK_URL", "").strip()
N8N_CRITICAL_ALERT_WEBHOOK_URL = os.environ.get("N8N_CRITICAL_ALERT_WEBHOOK_URL", "").strip()
N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL = os.environ.get("N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL", "").strip()
N8N_WEBHOOK_ALLOWED_HTTP_HOSTS = {
    h.strip().lower()
    for h in os.environ.get(
        "N8N_WEBHOOK_ALLOWED_HTTP_HOSTS",
        "n8n,simbionte-n8n,localhost,127.0.0.1",
    ).split(",")
    if h.strip()
}
N8N_WEBHOOK_HMAC_SECRET = os.environ.get("N8N_WEBHOOK_HMAC_SECRET", "").strip()
N8N_INTERNAL_API_TOKEN = os.environ.get("N8N_INTERNAL_API_TOKEN", "").strip()

# ---------------------------------------------------------------------------
# Motor IA — Configuración
#
# Modelos por defecto: se usan alias "-latest" para que Google y DeepSeek
# gestionen las retiradas de versión. Un ID de modelo fijado a mano en el código
# es exactamente lo que dejó el OCR caído al retirarse gemini-2.0-flash.
# ---------------------------------------------------------------------------

GOOGLE_API_KEY = os.environ.get("GOOGLE_API_KEY", "")
# ── Claves IA (Sistema 1 Gemini OCR + Sistema 2 DeepSeek) ───────────────────
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")

#: Modelo multimodal para OCR de facturas (Sistema 1).
GEMINI_OCR_MODEL = os.environ.get("GEMINI_OCR_MODEL", "gemini-flash-lite-latest")

#: Modelo de razonamiento principal (Sistema 2 y agente CFO).
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")

#: Versión del bloque estático Anti-HERMES. Es la CLAVE DE INVALIDACIÓN de la
#: caché explícita de Gemini: al cambiar `ai_core/static_rules/anti_hermes_v1.md`
#: hay que subir este valor, o se servirá contenido obsoleto desde la caché.
AI_STATIC_RULES_VERSION = os.environ.get("AI_STATIC_RULES_VERSION", "1.1.1")

#: Techo de tokens de entrada por llamada. Protege CALIDAD y LATENCIA, no coste:
#: DeepSeek factura plano con 1M de ventana, así que un techo no ahorra dinero.
#: Actúa como DETECTOR DE CONTEXTOS ANÓMALOS.
#:
#: Fijado a ~2,7x la huella medida de una recuperación RAG completa
#: (7.320 tokens: 1.652 reglas + 26 perfil + 3.959 dinámico).
#: Recalibrar con datos reales:  python manage.py calibrate_token_budget
AI_INPUT_CEILING_TOKENS = int(os.environ.get("AI_INPUT_CEILING_TOKENS", "20000"))

#: Modo simulación (datos demo sin API key).
#: ⚠️ CRÍTICO: en producción debe ser SIEMPRE False. Con True, un fallo de OCR
#: devuelve una factura de ejemplo con status "success" y el sistema la persiste
#: como si fuera real. Por defecto hereda de DEBUG para no romper el desarrollo.
AI_ALLOW_SIMULATION = os.environ.get(
    "AI_ALLOW_SIMULATION",
    "True" if DEBUG else "False",
).lower() in ("1", "true", "yes")

AI_ENGINE_SETTINGS = {
    "GOOGLE_API_KEY": GOOGLE_API_KEY,
    "DEEPSEEK_API_KEY": DEEPSEEK_API_KEY,
    "GEMINI_OCR_MODEL": GEMINI_OCR_MODEL,
    "DEEPSEEK_MODEL": DEEPSEEK_MODEL,
}

# ---------------------------------------------------------------------------
# Fair Use — Cuota de procesamiento por plan (Ticket 2.2)
#
# ⚠️ NO CONFUNDIR CON EL PRESUPUESTO DE IA.
#   - `MONTHLY_BUDGET_EUR` (ai_core) limita EUROS de tokens: protege el coste.
#   - `PLAN_LIMITS` limita FACTURAS procesadas: define el contrato del plan.
#   Son dos medidores distintos y no se mezclan.
#
# El límite NUNCA debe escribirse como literal en una vista: la misma cifra
# alimenta el bloqueo, la API de consumo y el copy comercial.
# ---------------------------------------------------------------------------

#: Modo de aplicación del límite. Ver `billing.services.fair_use`.
#:   off     → solo mide
#:   warn    → por defecto: registra aviso y emite QuotaNudge al 80%/100% sin bloquear
#:   enforce → bloquea la ingesta OCR al agotarse la cuota
FAIR_USE_ENFORCEMENT = os.environ.get("FAIR_USE_ENFORCEMENT", "warn")

#: Fracción del límite a partir de la cual se emite el aviso preventivo.
FAIR_USE_WARNING_RATIO = float(os.environ.get("FAIR_USE_WARNING_RATIO", "0.8"))

#: `max_locals = None` documenta la intención de producto (grupos hosteleros),
#: NO una capacidad implementada: hoy `Restaurant.owner` es OneToOne, así que
#: una cuenta no puede tener dos locales. Ver Ticket 2.2 §7.1.
#: `max_invoices_per_month = 0` significa "sin OCR" (el Sandbox no procesa).
PLAN_LIMITS = {
    "FREE": {
        "max_locals": 1,
        "max_invoices_per_month": int(os.environ.get("FAIR_USE_FREE_INVOICE_LIMIT", "0")),
    },
    "PRO_TRIAL": {
        "max_locals": 1,
        "max_invoices_per_month": int(os.environ.get("FAIR_USE_TRIAL_INVOICE_LIMIT", "30")),
    },
    "BETA_FOUNDER": {
        "max_locals": 1,
        "max_invoices_per_month": int(os.environ.get("FAIR_USE_BETA_INVOICE_LIMIT", "150")),
    },
    "PRO": {
        "max_locals": 1,
        "max_invoices_per_month": int(os.environ.get("FAIR_USE_PRO_INVOICE_LIMIT", "500")),
    },
    "ENTERPRISE": {
        "max_locals": None,
        "max_invoices_per_month": int(os.environ.get("FAIR_USE_ENTERPRISE_INVOICE_LIMIT", "5000")),
    },
}

#: Plan aplicado cuando el plan del tenant no se puede determinar.
FAIR_USE_DEFAULT_PLAN = os.environ.get("FAIR_USE_DEFAULT_PLAN", "PRO")

#: Destino del CTA de upsell que acompaña a todo bloqueo. Una sola URL para
#: todos los canales (API, email, panel), para que la oferta no se contradiga.
FAIR_USE_ENTERPRISE_CTA_URL = os.environ.get(
    "FAIR_USE_ENTERPRISE_CTA_URL", "https://app.simbionte.net/pricing?intent=enterprise"
)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "config": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "ai_core": {"handlers": ["console"], "level": "DEBUG", "propagate": False},
        "finance": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "users": {"handlers": ["console"], "level": "INFO", "propagate": False},
        # Celery limpia `get_logger("celery").handlers` durante worker startup
        # (`setup_logging_subsystem` con `worker_hijack_root_logger=True`).
        # Mantener `propagate=False` dejaba a `celery.*` sin handlers ni propagación
        # (agujero negro total de logs/tracebacks). Con `propagate=True` y `handlers=[]`,
        # Gunicorn/Django emite una sola vez vía `root`→`console` y Celery respeta `--loglevel`.
        "celery":           {"handlers": [],          "level": "NOTSET", "propagate": True},
        "pos_integrations": {"handlers": ["console"], "level": "DEBUG",  "propagate": False},
    },
}

# ---------------------------------------------------------------------------
# Encriptación a nivel de modelo — django-cryptography
# Protege tokens de terceros (TPV/POS) almacenados en la BBDD.
# NUNCA hardcodear la clave. Leer SIEMPRE desde el .env.
# Para generar una nueva clave en Python:
#   from cryptography.fernet import Fernet; key = Fernet.generate_key().decode()
# ---------------------------------------------------------------------------

CRYPTOGRAPHY_KEY = os.environ.get("CRYPTOGRAPHY_KEY", "")

# ---------------------------------------------------------------------------
# Feature Flag — Interruptor Global de Sandbox / Mocks (TPV y Servicios)
# ---------------------------------------------------------------------------
# ⚠️  VALOR POR DEFECTO = False (producción segura)
# Si esta variable no está declarada en el entorno, el sistema usará las
# llamadas HTTP reales a los TPVs y entidades financieras. Para activar los
# mocks en local o staging de prueba, declara USE_SANDBOX_MOCKS=True.
#
# Riesgo si fuera True por defecto: en Railway/producción, los clientes
# reales recibirían payloads sintéticos en lugar de sincronización real.
# ---------------------------------------------------------------------------
USE_SANDBOX_MOCKS: bool = os.environ.get("USE_SANDBOX_MOCKS", "False").lower() in ("true", "1", "t")
USE_MOCK_POS_DATA: bool = os.environ.get("USE_MOCK_POS_DATA", str(USE_SANDBOX_MOCKS)).lower() in ("true", "1", "t")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "t")


# ---------------------------------------------------------------------------
# Feature Flags — Aislamiento Beta Cerrada (Sandbox & módulos diferidos)
# En producción arrancan en False para proteger a los 4 locales Beta;
# en entorno de test mantienen True salvo override explícito.
# ---------------------------------------------------------------------------
_FEATURE_DEFAULT = True if _IS_TESTING else False
FEATURE_OPEN_BANKING_ENABLED: bool = _env_bool("FEATURE_OPEN_BANKING_ENABLED", _FEATURE_DEFAULT)
FEATURE_POS_INTEGRATION_ENABLED: bool = _env_bool("FEATURE_POS_INTEGRATION_ENABLED", _FEATURE_DEFAULT)
FEATURE_BILLING_CHECKOUT_ENABLED: bool = _env_bool("FEATURE_BILLING_CHECKOUT_ENABLED", _FEATURE_DEFAULT)
FEATURE_CFO_CHAT_ENABLED: bool = _env_bool("FEATURE_CFO_CHAT_ENABLED", _FEATURE_DEFAULT)

# ---------------------------------------------------------------------------
# Sprint B2 — Techos Financieros IA (<= 50 €/mes), OCR PDF & Cortafuegos Legal
# ---------------------------------------------------------------------------

BETA_GLOBAL_MONTHLY_AI_CAP_EUR: Decimal = Decimal(
    os.environ.get("BETA_GLOBAL_MONTHLY_AI_CAP_EUR", "15.00") or "15.00"
)
BETA_TENANT_MONTHLY_AI_CAP_EUR: Decimal = Decimal(
    os.environ.get("BETA_TENANT_MONTHLY_AI_CAP_EUR", "2.50") or "2.50"
)
GEMINI_REQUEST_TIMEOUT_SECONDS: float = float(
    os.environ.get("GEMINI_REQUEST_TIMEOUT_SECONDS", "60.0") or "60.0"
)
MAX_PDF_PAGES: int = max(1, int(os.environ.get("MAX_PDF_PAGES", "10") or "10"))
STRICT_PDF_STRUCTURE: bool = _env_bool(
    "STRICT_PDF_STRUCTURE",
    default=not _IS_TESTING,
)
ENFORCE_LEGAL_CONSENT_ON_UPLOAD: bool = _env_bool(
    "ENFORCE_LEGAL_CONSENT_ON_UPLOAD",
    default=not _IS_TESTING,
)
LEGAL_TERMS_VERSION: str = (
    os.environ.get("LEGAL_TERMS_VERSION", "beta-v1.0") or "beta-v1.0"
).strip()

# ---------------------------------------------------------------------------
# Celery y Redis — Motor Asíncrono
# ---------------------------------------------------------------------------

def _resolve_celery_endpoints(
    broker_url: str | None = None,
    result_backend: str | None = None,
    redis_url: str | None = None,
    *,
    is_testing: bool = False,
) -> tuple[str, str]:
    """
    Resuelve CELERY_BROKER_URL y CELERY_RESULT_BACKEND respetando primero las
    variables explícitas de Celery antes de usar memoria en tests, REDIS_URL o el default local.
    """
    default_redis_url = (redis_url or "").strip() or "redis://localhost:6379/0"
    explicit_broker = (broker_url or "").strip()
    explicit_backend = (result_backend or "").strip()
    resolved_broker = explicit_broker or ("memory://" if is_testing else default_redis_url)
    resolved_backend = explicit_backend or (
        "cache+memory://" if is_testing else default_redis_url
    )
    return resolved_broker, resolved_backend


CELERY_BROKER_URL, CELERY_RESULT_BACKEND = _resolve_celery_endpoints(
    broker_url=os.environ.get("CELERY_BROKER_URL", ""),
    result_backend=os.environ.get("CELERY_RESULT_BACKEND", ""),
    redis_url=os.environ.get("REDIS_URL", ""),
    is_testing=_IS_TESTING,
)
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
# Garantiza reintentos de conexión al broker en startup (y elimina CPendingDeprecationWarning)
CELERY_BROKER_CONNECTION_RETRY = True
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
# Permite reintentar errores de canal/protocolo Redis (ResponseError/ChannelError) fuera de ensure_connection
CELERY_BROKER_CHANNEL_ERROR_RETRY = True
# `socket_timeout` debe superar con holgura el `brpop_timeout` (1s) de Kombu Redis
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "visibility_timeout": 3600,
    "socket_connect_timeout": 5,
    "socket_timeout": 10,
    "socket_keepalive": True,
    "retry_on_timeout": True,
    "health_check_interval": 25,
}
CELERY_REDIS_SOCKET_CONNECT_TIMEOUT = 5
CELERY_REDIS_RETRY_ON_TIMEOUT = True
CELERY_REDIS_SOCKET_KEEPALIVE = True
CELERY_REDIS_BACKEND_HEALTH_CHECK_INTERVAL = 25

_config_logger = logging.getLogger("config.settings")


def emit_startup_infrastructure_log(
    *,
    caches_cfg: dict[str, dict[str, Any]] | None = None,
    redis_url: str | None = None,
    celery_broker_url: str | None = None,
    is_testing: bool | None = None,
    debug: bool | None = None,
    source: str = "runtime",
) -> None:
    """
    Emite un diagnóstico seguro (con URLs redactadas) indicando el backend de
    caché activo ('RedisCache' vs 'LocMemCache') y el broker Celery resuelto.
    """
    effective_is_testing = _IS_TESTING if is_testing is None else is_testing
    if effective_is_testing:
        return

    effective_caches = CACHES if caches_cfg is None else caches_cfg
    effective_redis_url = REDIS_URL if redis_url is None else redis_url
    effective_broker = CELERY_BROKER_URL if celery_broker_url is None else celery_broker_url
    effective_debug = DEBUG if debug is None else debug

    default_cache = (effective_caches or {}).get("default", {})
    backend = str(default_cache.get("BACKEND", "unknown"))
    location = str(default_cache.get("LOCATION", ""))
    pid = os.getpid()
    redacted_broker = _redact_endpoint_url(effective_broker) or "<unconfigured>"

    if backend.endswith(".RedisCache"):
        redacted_cache_loc = _redact_redis_url(location or effective_redis_url)
        _config_logger.info(
            "[Startup:%s pid=%s] Cache 'default' activa: RedisCache (%s) | Celery broker: %s",
            source,
            pid,
            redacted_cache_loc,
            redacted_broker,
        )
    elif not (effective_redis_url or "").strip():
        _config_logger.warning(
            "[Startup:%s pid=%s] REDIS_URL no configurada o vacía — Cache 'default' activa: LocMemCache "
            "(estado local por worker, NO compartido para WebAuthn/throttling entre procesos) | Celery broker: %s",
            source,
            pid,
            redacted_broker,
        )
    else:
        _config_logger.warning(
            "[Startup:%s pid=%s] Cache 'default' degradada a LocMemCache (REDIS_URL=%s) — "
            "estado local por worker, NO compartido entre procesos | Celery broker: %s",
            source,
            pid,
            _redact_redis_url(effective_redis_url),
            redacted_broker,
        )

    if not effective_debug and _is_loopback_redis_url(effective_broker):
        _config_logger.warning(
            "[Startup:%s pid=%s] ADVERTENCIA: Celery broker apunta a loopback (%s) con DEBUG=False; "
            "configura REDIS_URL o CELERY_BROKER_URL si existen workers asíncronos activos.",
            source,
            pid,
            redacted_broker,
        )

# ---------------------------------------------------------------------------
# Celery Beat — Tareas periódicas
#
# QUÉ HAY AQUÍ Y QUÉ **NO** HAY
# -----------------------------
# El plan original del Ticket 2.1 proponía una tarea de "warmup de caché" a las
# 4:00 AM. Se ha DESCARTADO por dos razones:
#
#   1. La caché de DeepSeek es automática y se autolimpia "en horas o días". No se
#      puede precalentar de forma fiable, y forzarlo no aporta nada: lo que
#      garantiza el hit de caché es que el prefijo sea byte-idéntico en cada
#      petición, y de eso se encarga PromptBuilder, no un cron.
#      Ref: https://api-docs.deepseek.com/news/news0802/
#
#   2. **No existía Celery Beat en el proyecto** (ni `beat_schedule` ni
#      `django_celery_beat` ni servicio `beat` en docker-compose). La tarea del
#      plan nunca se habría ejecutado: habría dado la falsa sensación de estar
#      cubierto.
#
# Lo que SÍ hay es la limpieza de cachés explícitas de Gemini, que existe por una
# razón económica concreta: **un `CachedContent` se factura por almacenamiento
# mientras existe**. Sin esta tarea, los objetos huérfanos de tenants inactivos
# acumulan coste invisible.
# ---------------------------------------------------------------------------

CELERY_BEAT_SCHEDULE = {
    "purge-expired-ai-caches": {
        "task": "ai_core.tasks.purge_expired_ai_caches",
        "schedule": crontab(hour="4", minute="0"),
        "options": {"expires": 3600},
    },
    "audit-ai-token-budget": {
        "task": "ai_core.tasks.audit_ai_token_budget",
        "schedule": crontab(hour="6", minute="30"),
        "options": {"expires": 3600},
    },
    # Ticket 2.2: el límite Fair Use se aplica contra el libro de consumo, así
    # que esta tarea NO es correctiva sino de observabilidad: pone el espejo
    # `current_invoice_count` en su sitio para que los listados no mientan.
    "reconcile-usage-counters": {
        "task": "billing.tasks.reconcile_usage_counters",
        "schedule": crontab(hour="3", minute="30"),
        "options": {"expires": 3600},
    },
    # [S2-F3-03] Kill-Switch nocturno GDPR/PSD2 para trials cancelados o expirados (antes del sync 03:00).
    "revoke-expired-or-cancelled-trials": {
        "task": "finance.tasks.revoke_expired_or_cancelled_trials_task",
        "schedule": crontab(hour="2", minute="30"),
        "options": {"expires": 3600},
    },
    # [S1-F3-06] Sync bancaria nocturna: respeta el límite PSD2 de 4 syncs/24h y omite NORMA43.
    "sync-all-active-bank-connections": {
        "task": "finance.tasks.sync_all_active_bank_connections_task",
        "schedule": crontab(hour="3", minute="0"),
        "options": {"expires": 3600},
    },
    "sync-poster-catalog-wastes": {
        "task": "pos_integrations.tasks.sync_poster_catalog_and_wastes",
        "schedule": crontab(hour="4", minute="0"),
        "options": {"expires": 3600},
    },
    # [S2-F4-01] Orquestación WF-05 Día 5-6 de trial fuera de horas pico de hostelería (10:30 y 17:00 Europe/Madrid).
    "dispatch-trial-retention-day5-morning": {
        "task": "ai_core.tasks.dispatch_trial_retention_day5_task",
        "schedule": crontab(hour="10", minute="30"),
        "options": {"expires": 3600},
    },
    "dispatch-trial-retention-day5-afternoon": {
        "task": "ai_core.tasks.dispatch_trial_retention_day5_task",
        "schedule": crontab(hour="17", minute="0"),
        "options": {"expires": 3600},
    },
}
CELERY_TIMEZONE = TIME_ZONE

# ---------------------------------------------------------------------------
# Email / SMTP — Motor de Notificaciones (Feedback y Alertas)
# ---------------------------------------------------------------------------
# En producción, añade estas variables a tu .env o Railway Secrets:
#   EMAIL_HOST           → smtp.gmail.com  /  smtp.sendgrid.net  etc.
#   EMAIL_PORT           → 587
#   EMAIL_HOST_USER      → tu@email.com
#   EMAIL_HOST_PASSWORD  → contraseña o app-password
#   EMAIL_USE_TLS        → True
#   DEFAULT_FROM_EMAIL   → noreply@simbionte.net
#
# Si las variables no están presentes, Django usa ConsoleEmailBackend
# (imprime el email en la terminal) — útil para desarrollo local.
# ---------------------------------------------------------------------------

_EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
if _EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = _EMAIL_HOST
    try:
        EMAIL_PORT = int(os.environ.get("EMAIL_PORT") or 587)
    except (ValueError, TypeError):
        EMAIL_PORT = 587
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True") == "True"
else:
    # Fallback: imprime el mail en consola (no requiere servidor SMTP)
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@simbionte.net")

# ---------------------------------------------------------------------------
# django-allauth & dj-rest-auth (SSO / OAuth 2.0)
# ---------------------------------------------------------------------------
SITE_ID = 1

REST_AUTH = {
    "USE_JWT": True,
    "TOKEN_MODEL": None,
    "SESSION_LOGIN": False,
    "JWT_AUTH_HTTPONLY": False,
    "JWT_TOKEN_CLAIMS_SERIALIZER": "users.serializers.CustomTokenObtainPairSerializer",
    "USER_DETAILS_SERIALIZER": "users.serializers.MeSerializer",
}

ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_SIGNUP_FIELDS = ['email*', 'password1*', 'password2*']
ACCOUNT_LOGIN_METHODS = {'email'}
ACCOUNT_EMAIL_VERIFICATION = 'none'
HEADLESS_ONLY = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True


SOCIALACCOUNT_PROVIDERS = {
    'google': {
        'APP': {
            'client_id': (
                os.environ.get('GOOGLE_OAUTH_CLIENT_ID')
                or os.environ.get('GOOGLE_CLIENT_ID')
                or os.environ.get('AUTH_GOOGLE_ID', '')
            ),
            'secret': (
                os.environ.get('GOOGLE_OAUTH_CLIENT_SECRET')
                or os.environ.get('GOOGLE_CLIENT_SECRET')
                or os.environ.get('AUTH_GOOGLE_SECRET', '')
            ),
            'key': '',
        },
        'SCOPE': [
            'profile',
            'email',
        ],
        'AUTH_PARAMS': {
            'access_type': 'online',
        },
        'VERIFIED_EMAIL': False,
        'EMAIL_AUTHENTICATION': True,
    }
}

# Social Auth settings
GOOGLE_AUTH_CALLBACK_URL = os.environ.get(
    "GOOGLE_AUTH_CALLBACK_URL",
    "http://localhost:3000/api/auth/callback/google",
).strip().rstrip("/")


def _build_google_allowed_callbacks(
    primary_callback: str,
    frontend_origins: list[str],
) -> list[str]:
    """Construye la lista blanca de callbacks OAuth2 de Google sin open redirects."""
    allowed: list[str] = []
    default_callbacks = [
        "http://localhost:3000/api/auth/callback/google",
        "https://app.simbionte.net/api/auth/callback/google",
    ]
    extra_callbacks = os.environ.get("GOOGLE_AUTH_ALLOWED_CALLBACKS", "")
    for candidate in [primary_callback, *default_callbacks, *extra_callbacks.split(",")]:
        normalized = candidate.strip().rstrip("/")
        if normalized and normalized.startswith(("http://", "https://")) and normalized not in allowed:
            allowed.append(normalized)
    for origin in frontend_origins:
        origin_clean = origin.strip().rstrip("/")
        if origin_clean and origin_clean.startswith(("http://", "https://")):
            cb = f"{origin_clean}/api/auth/callback/google"
            if cb not in allowed:
                allowed.append(cb)
    return allowed


GOOGLE_AUTH_ALLOWED_CALLBACKS = _build_google_allowed_callbacks(
    GOOGLE_AUTH_CALLBACK_URL,
    CORS_ALLOWED_ORIGINS,
)


def _parse_webauthn_origins(raw_origins: str) -> list[str]:
    """Normaliza la lista de orígenes WebAuthn separados por coma."""
    origins: list[str] = []
    for item in (raw_origins or "").split(","):
        normalized = item.strip().rstrip("/")
        if normalized and normalized not in origins:
            origins.append(normalized)
    return origins


# WebAuthn specific settings
WEBAUTHN_RP_ID = os.environ.get("WEBAUTHN_RP_ID", "localhost").strip()
WEBAUTHN_RP_NAME = os.environ.get("WEBAUTHN_RP_NAME", "Simbionte Auth").strip()
WEBAUTHN_ORIGIN = os.environ.get("WEBAUTHN_ORIGIN", "http://localhost:3000")
WEBAUTHN_EXPECTED_ORIGINS = _parse_webauthn_origins(WEBAUTHN_ORIGIN) or ["http://localhost:3000"]

# ---------------------------------------------------------------------------
# Observabilidad: Sentry RGPD-Safe (solo cuando SENTRY_DSN está activo y fuera de tests)
# ---------------------------------------------------------------------------
_SENTRY_DSN = os.environ.get("SENTRY_DSN", "").strip()
if _SENTRY_DSN and not _IS_TESTING:
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration

    sentry_sdk.init(
        dsn=_SENTRY_DSN,
        integrations=[DjangoIntegration(), CeleryIntegration()],
        send_default_pii=False,
        traces_sample_rate=float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.1")),
        environment=os.environ.get("SENTRY_ENVIRONMENT", "production"),
    )

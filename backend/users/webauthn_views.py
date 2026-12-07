import base64
import json
import logging
from typing import Any, cast

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.core.cache import cache
from django.db import transaction
from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.options_to_json import options_to_json
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    UserVerificationRequirement,
)

from .models import CustomUser, WebAuthnCredential
from .serializers import CustomTokenObtainPairSerializer, MeSerializer
from .throttling import AuthMutationRateThrottle

logger = logging.getLogger(__name__)
User = get_user_model()

CHALLENGE_TIMEOUT = 300  # 5 minutos de validez para el reto
_WEBAUTHN_CACHE_UNAVAILABLE_MSG = (
    "El servicio de verificación biométrica no está disponible temporalmente. Inténtalo de nuevo."
)


class _WebAuthnCacheUnavailableError(Exception):
    """Indica que el backend de caché (Redis) no está disponible."""


try:
    from config import settings as _boot_settings

    _BOOT_EXPECTED_ORIGINS = [
        str(item).strip().rstrip("/")
        for item in getattr(_boot_settings, "WEBAUTHN_EXPECTED_ORIGINS", [])
        if str(item).strip()
    ]
except Exception:
    _BOOT_EXPECTED_ORIGINS = []

_WEBAUTHN_ALLOWED_KEYS = frozenset(
    {"id", "rawId", "response", "type", "authenticatorAttachment", "clientExtensionResults"}
)


def _get_rp_id() -> str:
    return str(getattr(settings, "WEBAUTHN_RP_ID", "localhost") or "localhost").strip()


def _get_rp_name() -> str:
    return str(getattr(settings, "WEBAUTHN_RP_NAME", "Simbionte Auth") or "Simbionte Auth").strip()


def _get_expected_origins() -> list[str]:
    """
    Resuelve dinámicamente los orígenes WebAuthn permitidos en cada petición
    para soportar múltiples dominios y @override_settings en tests.
    """
    configured = [
        str(item).strip().rstrip("/")
        for item in (getattr(settings, "WEBAUTHN_EXPECTED_ORIGINS", None) or [])
        if str(item).strip()
    ]
    if configured and configured != _BOOT_EXPECTED_ORIGINS:
        return configured

    raw_origin = str(getattr(settings, "WEBAUTHN_ORIGIN", "") or "")
    parsed: list[str] = []
    for item in raw_origin.split(","):
        normalized = item.strip().rstrip("/")
        if normalized and normalized not in parsed:
            parsed.append(normalized)
    if parsed:
        return parsed
    return configured or ["http://localhost:3000"]


def _sanitize_webauthn_credential(data: Any) -> dict[str, Any]:
    """Filtra el payload WebAuthn dejando únicamente campos estándar W3C."""
    if not isinstance(data, dict):
        return {}
    sanitized = {key: data[key] for key in _WEBAUTHN_ALLOWED_KEYS if key in data}
    if "rawId" in sanitized and "id" not in sanitized:
        sanitized["id"] = str(sanitized["rawId"]).rstrip("=")
    elif "id" in sanitized and "rawId" not in sanitized:
        sanitized["rawId"] = sanitized["id"]
    return sanitized


def _consume_challenge(cache_key: str) -> bytes | None:
    """
    Recupera y consume atómicamente el reto WebAuthn desde caché.
    Lanza _WebAuthnCacheUnavailableError si el backend de caché falla por red/IO
    (fail-closed con HTTP 503, nunca bypass de replay protection).
    """
    lock_key = f"{cache_key}:lock"
    try:
        if not cache.add(lock_key, "1", timeout=5):
            return None
        try:
            raw_value = cache.get(cache_key)
            if not raw_value:
                return None
            if not cache.delete(cache_key):
                return None
        finally:
            try:
                cache.delete(lock_key)
            except (RedisError, OSError):
                logger.warning("[WebAuthn] No se pudo liberar lock %s por caída de caché.", lock_key)
    except (RedisError, OSError) as exc:
        logger.error("[WebAuthn] Error de caché consumiendo reto (%s): %s", cache_key, exc)
        raise _WebAuthnCacheUnavailableError(str(exc)) from exc

    if isinstance(raw_value, bytes):
        return raw_value
    if isinstance(raw_value, str):
        try:
            return base64url_to_bytes(raw_value.strip())
        except (ValueError, TypeError):
            return raw_value.encode("utf-8")
    return None


def _find_user_credential(user: Any, data: Any) -> WebAuthnCredential | None:
    """Busca la credencial registrada del usuario tolerando id/rawId y padding '='."""
    if not isinstance(data, dict):
        return None
    raw_id = data.get("id") or data.get("rawId")
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None

    stripped = raw_id.strip()
    unpadded = stripped.rstrip("=")
    candidates = [stripped, unpadded]
    pad_len = (-len(unpadded)) % 4
    if pad_len:
        candidates.append(f"{unpadded}{'=' * pad_len}")
    try:
        candidates.append(bytes_to_base64url(base64url_to_bytes(stripped)))
    except (ValueError, TypeError):
        pass

    unique_candidates = list(dict.fromkeys(candidates))
    return user.webauthn_credentials.filter(credential_id__in=unique_candidates).first()


class GenerateRegistrationOptionsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = cast(CustomUser, request.user)
        full_name = getattr(user, "full_name", "") or user.email
        exclude_credentials = []
        for cred in user.webauthn_credentials.all():
            try:
                exclude_credentials.append(
                    PublicKeyCredentialDescriptor(id=base64url_to_bytes(cred.credential_id))
                )
            except Exception:
                continue

        options = generate_registration_options(
            rp_id=_get_rp_id(),
            rp_name=_get_rp_name(),
            user_id=str(user.id).encode("utf-8"),
            user_name=user.email,
            user_display_name=full_name,
            authenticator_selection=AuthenticatorSelectionCriteria(
                user_verification=UserVerificationRequirement.PREFERRED,
            ),
            exclude_credentials=exclude_credentials,
        )
        try:
            cache.set(
                f"webauthn_reg_challenge_{user.id}",
                bytes_to_base64url(options.challenge),
                timeout=CHALLENGE_TIMEOUT,
            )
        except (RedisError, OSError) as exc:
            logger.error("[WebAuthn Reg] Error guardando reto en caché para user_id=%s: %s", user.id, exc)
            return Response(
                {"error": _WEBAUTHN_CACHE_UNAVAILABLE_MSG},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(json.loads(options_to_json(options)))


class VerifyRegistrationView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = cast(CustomUser, request.user)
        try:
            expected_challenge = _consume_challenge(f"webauthn_reg_challenge_{user.id}")
        except _WebAuthnCacheUnavailableError:
            return Response(
                {"error": _WEBAUTHN_CACHE_UNAVAILABLE_MSG},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if not expected_challenge:
            return Response(
                {"error": "No se encontró un reto activo o ha expirado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        credential_payload = _sanitize_webauthn_credential(request.data)
        try:
            credential = verify_registration_response(
                credential=credential_payload,
                expected_challenge=expected_challenge,
                expected_origin=_get_expected_origins(),
                expected_rp_id=_get_rp_id(),
                require_user_verification=False,
            )
            cred_id_str = bytes_to_base64url(credential.credential_id)
            if (
                WebAuthnCredential.objects.filter(credential_id=cred_id_str)
                .exclude(user=user)
                .exists()
            ):
                return Response(
                    {"error": "Esta credencial biométrica ya pertenece a otra cuenta."},
                    status=status.HTTP_409_CONFLICT,
                )

            pub_key_str = base64.b64encode(credential.credential_public_key).decode("utf-8")
            WebAuthnCredential.objects.update_or_create(
                credential_id=cred_id_str,
                defaults={
                    "user": user,
                    "public_key": pub_key_str,
                    "sign_count": credential.sign_count,
                },
            )
            return Response(
                {
                    "status": "ok",
                    "message": "Dispositivo vinculado correctamente con Passkey",
                }
            )
        except Exception as exc:
            logger.warning(
                "[WebAuthn Reg] Error verificando registro Passkey para user_id=%s: %s",
                user.id,
                exc,
            )
            return Response(
                {"error": "No se pudo verificar la credencial biométrica."},
                status=status.HTTP_400_BAD_REQUEST,
            )


class GenerateAuthenticationOptionsView(APIView):
    permission_classes = [AllowAny]

    def get_throttles(self):
        return [AuthMutationRateThrottle()]

    def post(self, request):
        email = str(request.data.get("email") or "").strip() if isinstance(request.data, dict) else ""
        if not email:
            return Response(
                {"error": "El correo electrónico es obligatorio"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        generic_unavailable = Response(
            {"error": "No se pudo iniciar la verificación biométrica para esta cuenta."},
            status=status.HTTP_400_BAD_REQUEST,
        )

        user = cast(
            CustomUser | None,
            User.objects.filter(email__iexact=email, is_active=True).first(),
        )
        if user is None:
            return generic_unavailable

        credentials = user.webauthn_credentials.all()
        if not credentials.exists():
            return generic_unavailable

        allow_credentials = []
        for cred in credentials:
            try:
                cred_bytes = base64url_to_bytes(cred.credential_id)
                allow_credentials.append(PublicKeyCredentialDescriptor(id=cred_bytes))
            except Exception:
                continue

        if not allow_credentials:
            return generic_unavailable

        options = generate_authentication_options(
            rp_id=_get_rp_id(),
            allow_credentials=allow_credentials,
            user_verification=UserVerificationRequirement.PREFERRED,
        )
        try:
            cache.set(
                f"webauthn_auth_challenge_{user.id}",
                bytes_to_base64url(options.challenge),
                timeout=CHALLENGE_TIMEOUT,
            )
        except (RedisError, OSError) as exc:
            logger.error("[WebAuthn Auth] Error guardando reto en caché para user_id=%s: %s", user.id, exc)
            return Response(
                {"error": _WEBAUTHN_CACHE_UNAVAILABLE_MSG},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(json.loads(options_to_json(options)))


class VerifyAuthenticationView(APIView):
    permission_classes = [AllowAny]

    def get_throttles(self):
        return [AuthMutationRateThrottle()]

    def post(self, request):
        generic_error = Response(
            {"error": "Verificación biométrica fallida"},
            status=status.HTTP_400_BAD_REQUEST,
        )

        if not isinstance(request.data, dict):
            return generic_error

        raw_email = request.data.get("email")
        email = raw_email.strip() if isinstance(raw_email, str) else ""
        body_credential_id = request.data.get("id") or request.data.get("rawId")
        if (
            not email
            or not isinstance(body_credential_id, str)
            or not body_credential_id.strip()
        ):
            return generic_error

        user = cast(
            CustomUser | None,
            User.objects.filter(email__iexact=email, is_active=True).first(),
        )
        if user is None:
            return generic_error

        user_cred = _find_user_credential(user, request.data)
        if user_cred is None:
            return generic_error

        try:
            expected_challenge = _consume_challenge(f"webauthn_auth_challenge_{user.id}")
        except _WebAuthnCacheUnavailableError:
            return Response(
                {"error": _WEBAUTHN_CACHE_UNAVAILABLE_MSG},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if not expected_challenge:
            return generic_error

        credential_payload = _sanitize_webauthn_credential(request.data)
        try:
            with transaction.atomic():
                locked_cred = (
                    WebAuthnCredential.objects.select_for_update()
                    .filter(pk=user_cred.pk, user=user)
                    .first()
                )
                if locked_cred is None:
                    return generic_error

                credential = verify_authentication_response(
                    credential=credential_payload,
                    expected_challenge=expected_challenge,
                    expected_origin=_get_expected_origins(),
                    expected_rp_id=_get_rp_id(),
                    credential_public_key=base64.b64decode(locked_cred.public_key),
                    credential_current_sign_count=locked_cred.sign_count,
                    require_user_verification=False,
                )

                locked_cred.sign_count = credential.new_sign_count
                locked_cred.save(update_fields=["sign_count"])

            refresh = cast(Any, CustomTokenObtainPairSerializer.get_token(user))
            update_last_login(CustomUser, user)

            return Response(
                {
                    "refresh": str(refresh),
                    "access": str(refresh.access_token),
                    "user": MeSerializer(user).data,
                }
            )
        except Exception as exc:
            logger.warning(
                "[WebAuthn Auth] Verificación biométrica fallida para user_id=%s: %s",
                user.id,
                exc,
            )
            return generic_error


class WebAuthnCredentialsListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = cast(CustomUser, request.user)
        credentials = user.webauthn_credentials.all().values("id", "credential_id", "created_at")
        return Response(list(credentials))

    def delete(self, request, pk=None):
        if not pk:
            return Response({"error": "ID required"}, status=status.HTTP_400_BAD_REQUEST)
        user = cast(CustomUser, request.user)
        deleted_count, _ = user.webauthn_credentials.filter(pk=pk).delete()
        if deleted_count == 0:
            return Response({"error": "Credencial no encontrada"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": "deleted"})

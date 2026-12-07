import logging
import re
import secrets
from urllib.parse import quote

import requests
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import Restaurant
from users.permissions import IsOwnerRole, IsProPlan, is_active_pro_or_valid_trial
from .models import POSConnection, PosterIntegration
from .views import pos_integration_disabled_response

logger = logging.getLogger(__name__)

_POSTER_STATE_TTL = 600
_POSTER_ACCOUNT_RE = re.compile(r"^[a-zA-Z0-9-]{1,64}$")
_POSTER_STATE_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


class PosterOAuthInitView(APIView):
    """
    Inicia el flujo OAuth2 de Poster POS generando un token state anti-CSRF en caché.
    """

    permission_classes = [IsAuthenticated, IsOwnerRole, IsProPlan]

    def get(self, request):
        disabled_resp = pos_integration_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        client_id = str(getattr(settings, "POSTER_CLIENT_ID", "") or "").strip()
        if not client_id:
            return Response(
                {"error": "Poster OAuth no está configurado en el servidor."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        redirect_uri = str(
            getattr(
                settings,
                "POSTER_REDIRECT_URI",
                "https://api.simbionte.net/api/v1/pos/poster/callback/",
            )
            or ""
        ).strip()

        state = secrets.token_urlsafe(32)
        try:
            cache.set(
                f"poster_oauth_state:{state}",
                {"user_id": request.user.id, "restaurant_id": restaurant.id},
                timeout=_POSTER_STATE_TTL,
            )
        except (RedisError, OSError) as exc:
            logger.error("[Poster OAuth] Error guardando state en caché (%s).", type(exc).__name__)
            return Response(
                {
                    "error": (
                        "El servicio de vinculación con Poster no está disponible "
                        "temporalmente. Inténtalo de nuevo."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        auth_url = (
            "https://joinposter.com/api/auth"
            f"?application_id={quote(client_id, safe='')}"
            f"&redirect_uri={quote(redirect_uri, safe='')}"
            "&response_type=code"
            f"&state={quote(state, safe='')}"
        )
        return Response({"auth_url": auth_url}, status=status.HTTP_200_OK)


class PosterOAuthCallbackView(APIView):
    """
    Callback para OAuth2. Maneja el redirect GET del navegador sin exigir header JWT,
    vinculando al tenant únicamente tras verificar y consumir el parámetro state.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        disabled_resp = pos_integration_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        frontend_base = str(
            getattr(settings, "FRONTEND_URL", "https://app.simbionte.net")
            or "https://app.simbionte.net"
        ).strip().rstrip("/")
        code = str(request.query_params.get("code") or "").strip()
        account_name = str(request.query_params.get("account") or "").strip()
        state = str(request.query_params.get("state") or "")

        if not _POSTER_STATE_RE.fullmatch(state):
            return redirect(f"{frontend_base}/connect-tpv?error=invalid_state")

        cache_key = f"poster_oauth_state:{state}"
        lock_key = f"{cache_key}:lock"
        try:
            if not cache.add(lock_key, "1", timeout=5):
                return redirect(f"{frontend_base}/connect-tpv?error=invalid_state")
            try:
                state_data = cache.get(cache_key)
                if not isinstance(state_data, dict) or not cache.delete(cache_key):
                    return redirect(f"{frontend_base}/connect-tpv?error=invalid_state")
            finally:
                try:
                    cache.delete(lock_key)
                except (RedisError, OSError):
                    logger.warning(
                        "[Poster OAuth] No se pudo liberar lock temporal de callback por caída de caché."
                    )
        except (RedisError, OSError) as exc:
            logger.error(
                "[Poster OAuth] Error de caché validando state en callback (%s).",
                type(exc).__name__,
            )
            return redirect(f"{frontend_base}/connect-tpv?error=cache_unavailable")

        if not code or not account_name:
            return redirect(f"{frontend_base}/connect-tpv?error=missing_params")

        if not _POSTER_ACCOUNT_RE.fullmatch(account_name):
            logger.warning("[Poster OAuth] Subdominio account rechazado por posible SSRF: %r", account_name)
            return redirect(f"{frontend_base}/connect-tpv?error=invalid_account")

        restaurant_id = state_data.get("restaurant_id")
        user_id = state_data.get("user_id")
        restaurant = (
            Restaurant.objects.select_related("owner")
            .filter(id=restaurant_id, owner_id=user_id)
            .first()
            if restaurant_id and user_id
            else None
        )
        if not restaurant:
            return redirect(f"{frontend_base}/connect-tpv?error=no_tenant")

        if not is_active_pro_or_valid_trial(restaurant.owner):
            return redirect(f"{frontend_base}/connect-tpv?error=plan_required")

        if POSConnection.objects.filter(
            provider_name=POSConnection.Provider.POSTER,
            merchant_id=account_name,
            is_active=True,
        ).exclude(user=restaurant.owner).exists():
            return redirect(f"{frontend_base}/connect-tpv?error=merchant_conflict")

        client_id = str(getattr(settings, "POSTER_CLIENT_ID", "") or "").strip()
        client_secret = str(getattr(settings, "POSTER_CLIENT_SECRET", "") or "").strip()
        redirect_uri = str(
            getattr(
                settings,
                "POSTER_REDIRECT_URI",
                "https://api.simbionte.net/api/v1/pos/poster/callback/",
            )
            or ""
        ).strip()

        if not client_id or not client_secret:
            logger.error("[Poster OAuth] POSTER_CLIENT_ID o POSTER_CLIENT_SECRET no configurados.")
            return redirect(f"{frontend_base}/connect-tpv?error=poster_not_configured")

        token_url = f"https://{account_name}.joinposter.com/api/auth/access_token"
        payload = {
            "application_id": client_id,
            "application_secret": client_secret,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code": code,
        }

        try:
            resp = requests.post(token_url, data=payload, timeout=10, allow_redirects=False)
            resp.raise_for_status()
            token_data = resp.json()
        except Exception:
            logger.error("[Poster OAuth] Falló el intercambio de token", exc_info=True)
            return redirect(f"{frontend_base}/connect-tpv?error=token_exchange_failed")

        access_token = token_data.get("access_token") if isinstance(token_data, dict) else None
        if not access_token:
            return redirect(f"{frontend_base}/connect-tpv?error=invalid_response")

        try:
            with transaction.atomic():
                if POSConnection.objects.filter(
                    provider_name=POSConnection.Provider.POSTER,
                    merchant_id=account_name,
                    is_active=True,
                ).exclude(user=restaurant.owner).exists():
                    return redirect(f"{frontend_base}/connect-tpv?error=merchant_conflict")

                integration, _ = PosterIntegration.objects.update_or_create(
                    tenant=restaurant,
                    defaults={
                        "poster_account_name": account_name,
                        "is_active": True,
                    },
                )
                integration.access_token = access_token
                integration.save()

                conn, _ = POSConnection.objects.update_or_create(
                    user=restaurant.owner,
                    provider_name=POSConnection.Provider.POSTER,
                    defaults={
                        "merchant_id": account_name,
                        "is_active": True,
                        "sync_status": POSConnection.SyncStatus.COMPLETED,
                        "last_sync": timezone.now(),
                    },
                )
                conn.access_token = access_token
                conn.save()
        except IntegrityError:
            logger.warning(
                "[Poster OAuth] Conflicto de merchant_id=%r en callback.",
                account_name,
            )
            return redirect(f"{frontend_base}/connect-tpv?error=merchant_conflict")

        return redirect(f"{frontend_base}/connect-tpv?status=success&provider=poster")

"""
users/urls.py
-------------
URLs de la app users para Simbionte v1.0.

Rutas bajo /api/v1/auth/ cuando se incluye desde config/urls.py.
"""

from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
    TokenVerifyView,
)

from .serializers import CustomTokenObtainPairSerializer
from .throttling import AuthMutationRateThrottle
from .views import (
    AcceptLegalTermsView,
    AdminRestaurantViewSet,
    AdminStatsView,
    AdminUserFeedbackView,
    BetaFeedbackViewSet,
    BetaLeadCaptureView,
    BetaLeadViewSet,
    ChangePasswordView,
    CompleteRegistrationView,
    GoogleLoginView,
    LemonSqueezyWebhookView,
    MeView,
    N8NWhatsAppChatWebhookView,
    RegisterView,
    RestaurantViewSet,
    SalesRepConversionsView,
    UpdateProfileView,
    UserFeedbackView,
)
from .webauthn_views import (
    GenerateAuthenticationOptionsView,
    GenerateRegistrationOptionsView,
    VerifyAuthenticationView,
    VerifyRegistrationView,
    WebAuthnCredentialsListView,
)


class CustomTokenObtainPairView(TokenObtainPairView):
    """Vista JWT que inyecta role, restaurant_id e is_pro en el token."""
    serializer_class = CustomTokenObtainPairSerializer

    def get_throttles(self):
        return [AuthMutationRateThrottle()]


class ThrottledTokenRefreshView(TokenRefreshView):
    """Renovación de token JWT protegida con rate-limit de mutación auth."""

    def get_throttles(self):
        return [AuthMutationRateThrottle()]


# ─── Router DRF ──────────────────────────────────────────────────────────────
router = DefaultRouter()
router.register(r"restaurant",   RestaurantViewSet,       basename="restaurant")
router.register(r"admin/leads",  BetaLeadViewSet,         basename="admin-lead")
router.register(r"admin/users",  AdminRestaurantViewSet,  basename="admin-user")
router.register(r"feedback",     BetaFeedbackViewSet,     basename="feedback")

urlpatterns = [
    # ─── Router ViewSets ─────────────────────────────────────────────────────
    path("", include(router.urls)),

    # ─── Autenticación JWT ───────────────────────────────────────────────────
    # POST   /api/v1/auth/login/          → Obtener access + refresh tokens
    path("login/",          CustomTokenObtainPairView.as_view(), name="auth_login"),
    path("token/",          CustomTokenObtainPairView.as_view(), name="auth_token"),
    # POST   /api/v1/auth/token/refresh/  → Renovar access token
    path("token/refresh/",  ThrottledTokenRefreshView.as_view(), name="token_refresh"),
    # POST   /api/v1/auth/token/verify/   → Verificar validez de un token
    path("token/verify/",   TokenVerifyView.as_view(),           name="token_verify"),

    # ─── Social & Passwordless Login ─────────────────────────────────────────
    path("social/google/", GoogleLoginView.as_view(), name="google_login"),
    path("webauthn/register/generate/", GenerateRegistrationOptionsView.as_view(), name="webauthn_register_gen"),
    path("webauthn/register/verify/", VerifyRegistrationView.as_view(), name="webauthn_register_verify"),
    path("webauthn/auth/generate/", GenerateAuthenticationOptionsView.as_view(), name="webauthn_auth_gen"),
    path("webauthn/auth/verify/", VerifyAuthenticationView.as_view(), name="webauthn_auth_verify"),
    path("webauthn/credentials/", WebAuthnCredentialsListView.as_view(), name="webauthn_credentials_list"),
    path("webauthn/credentials/<int:pk>/", WebAuthnCredentialsListView.as_view(), name="webauthn_credentials_delete"),

    # ─── Perfil de usuario ───────────────────────────────────────────────────
    # POST   /api/v1/auth/register/       → Registro nuevo OWNER + Restaurant
    path("register/",       RegisterView.as_view(),              name="auth_register"),
    path("onboarding/",     CompleteRegistrationView.as_view(),  name="auth_onboarding"),
    # GET    /api/v1/auth/me/             → Datos del usuario + restaurant
    path("me/",             MeView.as_view(),                    name="auth_me"),
    # GET|PATCH /api/v1/auth/profile/     → Actualizar perfil (retrocompat.)
    path("profile/",        UpdateProfileView.as_view(),         name="auth_profile"),
    # POST   /api/v1/auth/change-password/
    path("change-password/", ChangePasswordView.as_view(),       name="auth_change_password"),
    # POST   /api/v1/auth/accept-legal-terms/
    path("accept-legal-terms/", AcceptLegalTermsView.as_view(), name="auth_accept_legal_terms"),

    # ─── Leads (Landing /frontend-sandbox) ───────────────────────────────────
    # POST   /api/v1/auth/leads/capture/
    path("leads/capture/",  BetaLeadCaptureView.as_view(),       name="lead_capture"),

    # ─── Panel Admin (/frontend-admin) ───────────────────────────────────────
    # GET    /api/v1/auth/admin/stats/
    path("admin/stats/",    AdminStatsView.as_view(),            name="admin_stats"),
    # GET    /api/v1/auth/admin/user-feedback/
    path("admin/user-feedback/", AdminUserFeedbackView.as_view(), name="admin_user_feedback"),
    # GET    /api/v1/auth/sales-rep/conversions/
    path("sales-rep/conversions/", SalesRepConversionsView.as_view(), name="sales_rep_conversions"),

    # ─── Webhooks externos ───────────────────────────────────────────────────
    # POST   /api/v1/auth/webhooks/lemon-squeezy/
    path("webhooks/lemon-squeezy/", LemonSqueezyWebhookView.as_view(), name="lemon_squeezy_webhook"),
    # POST   /api/v1/auth/webhooks/n8n-whatsapp-chat/
    path("webhooks/n8n-whatsapp-chat/", N8NWhatsAppChatWebhookView.as_view(), name="n8n_whatsapp_chat_webhook"),

    # ─── Feedback de usuarios autenticados ────────────────────────────────────
    # POST   /api/v1/auth/user-feedback/
    path("user-feedback/", UserFeedbackView.as_view(), name="user_feedback"),
]

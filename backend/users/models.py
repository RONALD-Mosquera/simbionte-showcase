"""
users/models.py
---------------
Modelos centrales de usuarios y restaurantes para Simbionte.

Arquitectura Multi-Frontend:
  - /frontend (App Principal): OWNER, STAFF
  - /frontend-admin (Panel Interno): ADMIN_SIMBIONTE
  - /frontend-sandbox (Demo): acceso anónimo/lead

IMPORTANTE: AUTH_USER_MODEL = 'users.CustomUser' debe estar declarado
en settings.py ANTES de ejecutar las migraciones.
"""

from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING, Any

from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin,
)
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

# ---------------------------------------------------------------------------
# Manager personalizado para CustomUser
# ---------------------------------------------------------------------------

class CustomUserManager(BaseUserManager):
    """
    Manager para CustomUser. Usa 'email' como identificador único
    en lugar de 'username'.
    """

    def create_user(
        self,
        email: str,
        password: str | None = None,
        **extra_fields,
    ) -> CustomUser:
        if not email:
            raise ValueError(_("El campo email es obligatorio."))
        email = self.normalize_email(email)
        extra_fields.setdefault("is_active", True)
        if "phone" in extra_fields and isinstance(extra_fields["phone"], str):
            extra_fields["phone"] = extra_fields["phone"].strip() or None
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(
        self,
        email: str,
        password: str | None = None,
        **extra_fields,
    ) -> CustomUser:
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", CustomUser.Role.ADMIN_SIMBIONTE)

        if not extra_fields.get("is_staff"):
            raise ValueError(_("El superusuario debe tener is_staff=True."))
        if not extra_fields.get("is_superuser"):
            raise ValueError(_("El superusuario debe tener is_superuser=True."))

        return self.create_user(email, password, **extra_fields)


# ---------------------------------------------------------------------------
# CustomUser — Modelo de usuario principal
# ---------------------------------------------------------------------------

class CustomUser(AbstractBaseUser, PermissionsMixin):
    """
    Usuario personalizado de Simbionte.

    Roles:
      - OWNER: Propietario del restaurante (accede desde /frontend).
      - STAFF: Personal del restaurante con acceso limitado.
      - ADMIN_SIMBIONTE: Equipo interno (accede desde /frontend-admin).
      - SALES_REP: Comercial externo con acceso exclusivo a métricas agregadas sin PII.

    El campo 'restaurant' se vincula en el modelo Restaurant (FK inversa).
    Un OWNER puede tener un único Restaurant (OneToOne en Restaurant.owner).
    Un STAFF se vincula al Restaurant mediante el campo ForeignKey en Restaurant.
    """

    class Role(models.TextChoices):
        OWNER = "OWNER", _("Propietario")
        STAFF = "STAFF", _("Personal")
        ADMIN_SIMBIONTE = "ADMIN_SIMBIONTE", _("Admin Simbionte")
        SALES_REP = "SALES_REP", _("Comercial Externo")

    class SubscriptionStatus(models.TextChoices):
        FREE = "FREE", _("Gratuito / Sandbox")
        ON_TRIAL = "ON_TRIAL", _("En Trial 7 días")
        BETA_FOUNDER = "BETA_FOUNDER", _("Beta Fundador (60 días)")
        ACTIVE = "ACTIVE", _("Suscripción Activa")
        PAST_DUE = "PAST_DUE", _("Pago Pendiente / Fallido")
        CANCELLED = "CANCELLED", _("Cancelada")
        EXPIRED = "EXPIRED", _("Expirada")

    # --- Campos de identificación ---
    email = models.EmailField(
        _("correo electrónico"),
        unique=True,
        db_index=True,
    )
    first_name = models.CharField(_("nombre"), max_length=150, blank=True)
    last_name = models.CharField(_("apellidos"), max_length=150, blank=True)

    # --- Rol y permisos de acceso ---
    role = models.CharField(
        _("rol"),
        max_length=20,
        choices=Role.choices,
        default=Role.OWNER,
        db_index=True,
    )

    # --- Control del Plan SaaS ---
    is_pro = models.BooleanField(
        _("es pro"),
        default=False,
        help_text=_("Se activa mediante webhook de Lemon Squeezy al confirmar pago."),
    )
    subscription_plan = models.CharField(
        _("plan de suscripción"),
        max_length=20,
        choices=[
            ("FREE", "Simbionte Sandbox"),
            ("PRO", "Simbionte PRO"),
            ("ENTERPRISE", "Simbionte Enterprise"),
        ],
        default="FREE",
        blank=True,
    )
    subscription_status = models.CharField(
        _("estado de suscripción"),
        max_length=20,
        choices=SubscriptionStatus.choices,
        default=SubscriptionStatus.FREE,
        db_index=True,
    )
    has_paid_subscription = models.BooleanField(
        _("ha tenido suscripción pagada"),
        default=False,
        db_index=True,
    )
    trial_ends_at = models.DateTimeField(
        _("fin de trial"),
        null=True,
        blank=True,
    )
    beta_expires_at = models.DateTimeField(
        _("fin de beta fundadores"),
        null=True,
        blank=True,
        db_index=True,
    )
    beta_monthly_invoice_limit = models.PositiveIntegerField(
        _("cupo mensual OCR beta"),
        null=True,
        blank=True,
        help_text=_("Override configurable por restaurante del límite mensual de facturas en BETA_FOUNDER."),
    )
    subscription_renews_at = models.DateTimeField(
        _("fecha de renovación"),
        null=True,
        blank=True,
    )
    lemon_squeezy_customer_id = models.CharField(
        _("ID cliente Lemon Squeezy"),
        max_length=255,
        blank=True,
        null=True,
        unique=True,
        help_text=_("ID del customer en Lemon Squeezy (Merchant of Record)."),
    )
    lemon_squeezy_subscription_id = models.CharField(
        _("ID suscripción Lemon Squeezy"),
        max_length=255,
        blank=True,
        null=True,
        db_index=True,
    )
    sales_rep_code = models.CharField(
        _("código comercial"),
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )
    assigned_sales_rep_code = models.CharField(
        _("código comercial asignado"),
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        help_text=_("Código asignado a cuentas SALES_REP para consultar sus conversiones sin PII."),
    )

    # --- Datos de contacto ---
    phone = models.CharField(
        _("teléfono"),
        max_length=30,
        blank=True,
        null=True,
        unique=True,
    )

    # --- Flags de estado de Django ---
    is_active = models.BooleanField(_("activo"), default=True)  # type: ignore
    is_staff = models.BooleanField(
        _("es staff interno"),
        default=False,
        help_text=_("Permite acceso al admin de Django. Solo para equipo Simbionte."),
    )

    # --- Timestamps de auditoría ---
    date_joined = models.DateTimeField(_("fecha de registro"), default=timezone.now)
    last_login_ip = models.GenericIPAddressField(
        _("última IP de acceso"),
        null=True,
        blank=True,
    )
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    # --- Fuente de acceso (para trazabilidad multi-frontend) ---
    class AccessSource(models.TextChoices):
        FRONTEND = "FRONTEND", _("App Principal (/frontend)")
        ADMIN = "ADMIN", _("Panel Administrativo (/frontend-admin)")
        SANDBOX = "SANDBOX", _("Sandbox/Demo (/frontend-sandbox)")
        API = "API", _("API Directa")

    access_source = models.CharField(
        _("fuente de acceso"),
        max_length=20,
        choices=AccessSource.choices,
        default=AccessSource.FRONTEND,
        blank=True,
    )

    # --- Cortafuegos Legal Beta / RGPD / Anti-HERMES (Sprint B2) ---
    legal_terms_accepted_at = models.DateTimeField(
        _("aceptación términos legales"),
        null=True,
        blank=True,
    )
    legal_terms_version = models.CharField(
        _("versión términos legales"),
        max_length=32,
        blank=True,
        default="",
    )
    dpa_accepted_at = models.DateTimeField(
        _("aceptación DPA RGPD"),
        null=True,
        blank=True,
    )
    anti_hermes_disclaimed_at = models.DateTimeField(
        _("aceptación deslinde Anti-HERMES"),
        null=True,
        blank=True,
    )

    objects: CustomUserManager = CustomUserManager()

    if TYPE_CHECKING:
        id: Any
        restaurant: Any
        workplaces: Any

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []  # email ya está incluido en USERNAME_FIELD

    class Meta:
        verbose_name = _("Usuario")
        verbose_name_plural = _("Usuarios")
        ordering = ["-date_joined"]

    def __str__(self) -> str:
        return f"{self.email} [{self.role}]"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip() or self.email

    @property
    def is_owner(self) -> bool:
        return self.role == self.Role.OWNER

    @property
    def is_simbionte_admin(self) -> bool:
        return self.role == self.Role.ADMIN_SIMBIONTE

    @property
    def is_sales_rep(self) -> bool:
        return self.role == self.Role.SALES_REP

    @property
    def has_accepted_legal_terms(self) -> bool:
        return bool(
            self.legal_terms_accepted_at
            and self.dpa_accepted_at
            and self.anti_hermes_disclaimed_at
        )

    def mark_legal_terms_accepted(self, *, version: str | None = None, commit: bool = True) -> None:
        from django.conf import settings as django_settings
        from django.utils import timezone as django_timezone

        now = django_timezone.now()
        resolved_version = (
            (version or "").strip()[:32]
            or str(getattr(django_settings, "LEGAL_TERMS_VERSION", "beta-v1.0") or "beta-v1.0")[:32]
        )
        self.legal_terms_accepted_at = self.legal_terms_accepted_at or now
        self.dpa_accepted_at = self.dpa_accepted_at or now
        self.anti_hermes_disclaimed_at = self.anti_hermes_disclaimed_at or now
        self.legal_terms_version = resolved_version
        if commit:
            self.save(
                update_fields=[
                    "legal_terms_accepted_at",
                    "dpa_accepted_at",
                    "anti_hermes_disclaimed_at",
                    "legal_terms_version",
                ]
            )

    @property
    def get_restaurant(self) -> Restaurant | None:
        """Retorna el restaurante del usuario (tanto si es OWNER como STAFF)."""
        if self.role == self.Role.SALES_REP:
            return None
        if hasattr(self, "restaurant"):
            return self.restaurant
        return self.workplaces.first()

    def clean(self) -> None:
        super().clean()
        if isinstance(self.phone, str):
            cleaned = self.phone.strip()
            if not cleaned:
                self.phone = None
            else:
                from utils.m2m_hmac import normalize_e164_phone

                try:
                    self.phone = normalize_e164_phone(cleaned)
                except ValueError as exc:
                    raise ValidationError({"phone": str(exc)}) from exc

    def save(self, *args: Any, **kwargs: Any) -> None:
        if isinstance(self.phone, str):
            self.phone = self.phone.strip() or None
        super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# Restaurant — Modelo central de tenant
# ---------------------------------------------------------------------------

class Restaurant(models.Model):
    """
    Modelo de Restaurante. Es el 'Tenant' central de Simbionte.

    - Un OWNER (CustomUser) tiene un único Restaurant (OneToOne).
    - Los STAFF se vinculan aquí a través de la relación ManyToMany 'staff_members'.
    - Todos los modelos financieros (Invoice, LaborCost, etc.) tienen FK a Restaurant,
      garantizando el aislamiento total de datos entre tenants.
    """

    # --- Propietario del tenant ---
    owner = models.OneToOneField(
        "users.CustomUser",
        on_delete=models.CASCADE,
        related_name="restaurant",
        limit_choices_to={"role": CustomUser.Role.OWNER},
        verbose_name=_("propietario"),
    )

    # --- Personal con acceso al restaurante ---
    staff_members = models.ManyToManyField(
        "users.CustomUser",
        related_name="workplaces",
        blank=True,
        limit_choices_to={"role": CustomUser.Role.STAFF},
        verbose_name=_("personal"),
        help_text=_("Usuarios con rol STAFF que trabajan en este restaurante."),
    )

    # --- Datos del negocio ---
    name = models.CharField(_("nombre"), max_length=255)
    address = models.TextField(_("dirección"), blank=True, null=True)
    tax_id = models.CharField(
        _("CIF/NIF"),
        max_length=50,
        blank=True,
        null=True,
        unique=True,
        help_text=_("CIF del restaurante para cumplimiento fiscal (Ley Anti-HERMES)."),
    )
    city = models.CharField(_("ciudad"), max_length=100, blank=True)
    country = models.CharField(_("país"), max_length=100, default="España")
    phone = models.CharField(_("teléfono"), max_length=30, blank=True)
    website = models.URLField(_("web"), blank=True, null=True)

    # --- Plan SaaS (espejo del propietario, para consultas rápidas) ---
    is_pro = models.BooleanField(
        _("es pro"),
        default=False,
        help_text=_("Espejo de is_pro del propietario. Se actualiza via señal (signal)."),
    )
    # ⚠️ PROYECCIÓN, NO FUENTE DE VERDAD (Ticket 2.2)
    # El consumo real vive en `billing.ProcessingUsage` (una fila por factura
    # procesada). Este entero es un espejo del periodo `usage_period` para poder
    # pintar listados sin una consulta de conteo por fila. Ninguna decisión de
    # bloqueo se toma con él: se toma con el libro. Si divergen, manda el libro.
    current_invoice_count = models.PositiveIntegerField(
        _("facturas este mes"),
        default=0,
        help_text=_(
            "Espejo del consumo del periodo `usage_period`. La fuente de verdad es "
            "billing.ProcessingUsage; se reconcilia con "
            "'manage.py reconcile_usage_counters'."
        ),
    )
    usage_period = models.CharField(
        _("periodo de consumo"),
        max_length=7,
        blank=True,
        default="",
        help_text=_("Mes al que corresponde `current_invoice_count`, en formato 'YYYY-MM'."),
    )

    # --- Onboarding financiero histórico (3 meses) ---
    class HistoricalOnboardingStatus(models.TextChoices):
        PENDING = "PENDING", _("Pendiente")
        SKIPPED = "SKIPPED", _("Omitido")
        COMPLETED = "COMPLETED", _("Completado")

    historical_onboarding_status = models.CharField(
        _("estado onboarding histórico"),
        max_length=20,
        choices=HistoricalOnboardingStatus.choices,
        default=HistoricalOnboardingStatus.PENDING,
        db_index=True,
    )
    historical_onboarding_updated_at = models.DateTimeField(
        _("actualización onboarding histórico"),
        null=True,
        blank=True,
    )

    # --- Timestamps de auditoría ---
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    objects = models.Manager()

    if TYPE_CHECKING:
        id: Any
        owner: Any
        owner_id: int | None
        staff_members: Any
        invoices: Any

    class Meta:
        verbose_name = _("Restaurante")
        verbose_name_plural = _("Restaurantes")
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} (CIF: {self.tax_id or 'N/A'})"

    def clean(self) -> None:
        super().clean()
        if isinstance(self.tax_id, str):
            cleaned = self.tax_id.strip()
            if not cleaned:
                self.tax_id = None
            else:
                from .validators import validate_spanish_tax_id

                try:
                    self.tax_id = validate_spanish_tax_id(cleaned)
                except ValidationError as exc:
                    raise ValidationError({"tax_id": exc.messages}) from exc

    def save(self, *args: Any, **kwargs: Any) -> None:
        if isinstance(self.tax_id, str):
            self.tax_id = self.tax_id.strip() or None
        super().save(*args, **kwargs)

    @property
    def is_over_invoice_limit(self) -> bool:
        """¿Ha agotado el tenant la cuota de su plan en el periodo en curso?

        Delega en el motor Fair Use para que el límite tenga **una sola fuente**
        (antes había un 500 escrito a mano aquí y otro distinto en el copy
        comercial). La decisión de bloquear no se toma con esto: se toma contra
        el libro de consumo, que es la fuente de verdad.
        """
        from billing.services.fair_use import (
            invoice_limit_for,  # import diferido: evita ciclo
        )

        limit = invoice_limit_for(self)
        if limit is None:
            return False
        return self.current_invoice_count >= limit

    def get_tax_id_lock_reason(self) -> str | None:
        """
        Devuelve el motivo de bloqueo de edición del CIF/NIF o None si es editable.
        Se bloquea cuando existen facturas procesadas/consolidadas, el propietario
        ha iniciado trial/suscripción o existe rastro en TrialRegistry.
        """
        from finance.models import Invoice

        if self.invoices.filter(
            Q(status=Invoice.Status.PROCESSED) | Q(is_merged=True)
        ).exists():
            return str(
                _(
                    "No se puede modificar el CIF/NIF porque el restaurante ya tiene "
                    "facturas procesadas o consolidadas."
                )
            )

        owner = self.owner
        if (
            owner.subscription_status != CustomUser.SubscriptionStatus.FREE
            or owner.is_pro
            or TrialRegistry.has_used_trial(tax_id=self.tax_id, phone=owner.phone)
        ):
            return str(
                _(
                    "No se puede modificar el CIF/NIF porque la cuenta ya ha iniciado "
                    "un periodo de prueba o suscripción."
                )
            )
        return None


# ---------------------------------------------------------------------------
# BetaLead — Modelo de captura de leads (desde /frontend-sandbox)
# ---------------------------------------------------------------------------

class BetaLead(models.Model):
    """
    Captura de leads desde el /frontend-sandbox (simulador con Gated Content).
    No requiere autenticación; se captura WhatsApp para el funnel n8n.
    """

    class Status(models.TextChoices):
        NEW = "NEW", _("Nuevo")
        CONTACTED = "CONTACTED", _("Contactado")
        TRIAL = "TRIAL", _("En Trial")
        ACTIVE = "ACTIVE", _("Cliente Activo")
        CANCELED = "CANCELED", _("Cancelado")

    name = models.CharField(_("nombre"), max_length=150)
    restaurant_name = models.CharField(_("nombre del restaurante"), max_length=200)
    whatsapp = models.CharField(_("WhatsApp"), max_length=30, unique=True)
    email = models.EmailField(_("email"), blank=True, null=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
    )
    utm_source = models.CharField(
        _("UTM Source"),
        max_length=100,
        blank=True,
        help_text=_("Para trazabilidad de campañas Meta Ads / LinkedIn."),
    )
    utm_campaign = models.CharField(_("UTM Campaign"), max_length=100, blank=True)
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    objects = models.Manager()

    if TYPE_CHECKING:
        id: Any

    class Meta:
        verbose_name = _("Lead Beta")
        verbose_name_plural = _("Leads Beta")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.restaurant_name} ({self.name}) — {self.status}"


# ---------------------------------------------------------------------------
# BetaFeedback — Feedback de usuarios del sandbox
# ---------------------------------------------------------------------------

class BetaFeedback(models.Model):
    rating = models.IntegerField(_("valoración"))
    feedback_text = models.TextField(_("texto del feedback"))
    whatsapp = models.CharField(_("WhatsApp"), max_length=30, blank=True, null=True)
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)

    objects = models.Manager()

    if TYPE_CHECKING:
        id: Any

    class Meta:
        verbose_name = _("Feedback Beta")
        verbose_name_plural = _("Feedbacks Beta")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.rating} estrellas — {self.feedback_text[:40]}"


# ---------------------------------------------------------------------------
# UserFeedback — Feedback de usuarios autenticados (con email dispatch)
# ---------------------------------------------------------------------------

class UserFeedback(models.Model):
    """
    Captura el feedback del modal 'Danos tu opinión' de usuarios OWNER/STAFF.
    Al guardarse dispara un correo a info@simbionte.net con el resumen del
    restaurante, puntuación, mensaje y WhatsApp de contacto.
    """
    user = models.ForeignKey(
        "users.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="feedbacks",
        verbose_name=_("usuario"),
    )
    rating = models.IntegerField(
        _("valoración (1-5)"),
        default=0,
    )
    message = models.TextField(_("mensaje"))
    whatsapp = models.CharField(
        _("WhatsApp (opcional)"),
        max_length=30,
        blank=True,
        default="",
    )
    page_path = models.CharField(
        _("pantalla origen"),
        max_length=255,
        blank=True,
        default="",
    )
    created_at = models.DateTimeField(_("enviado en"), auto_now_add=True)

    objects = models.Manager()

    if TYPE_CHECKING:
        id: Any
        user: Any

    class Meta:
        verbose_name = _("Feedback de Usuario")
        verbose_name_plural = _("Feedbacks de Usuarios")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        user_str = str(self.user.email) if self.user else "Anónimo"
        return f"⭐ {self.rating} — {user_str} — {self.message[:40]}"

# ---------------------------------------------------------------------------
# WebAuthn Passkeys - Credenciales Biométricas
# ---------------------------------------------------------------------------

class WebAuthnCredential(models.Model):
    user = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="webauthn_credentials",
    )
    credential_id = models.CharField(max_length=255, unique=True)
    public_key = models.TextField()
    sign_count = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Credencial WebAuthn")
        verbose_name_plural = _("Credenciales WebAuthn")

    def __str__(self):
        return f"Passkey para {self.user.email}"


# ---------------------------------------------------------------------------
# GuaranteeRefundRegistry — Registro anonimizado de reembolsos (Opción A Blindada)
# ---------------------------------------------------------------------------

class GuaranteeRefundRegistry(models.Model):
    """
    Registro anonimizado mediante hashes SHA-256 de reembolsos de garantía B2B
    (14 días, máx. 1 reembolso por CIF/WhatsApp bajo Opción A Blindada, sin PII).
    """

    tax_id_sha256 = models.CharField(
        _("hash SHA-256 CIF/NIF"),
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )
    phone_sha256 = models.CharField(
        _("hash SHA-256 teléfono"),
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )
    restaurant_id = models.PositiveBigIntegerField(
        _("ID restaurante"),
        null=True,
        blank=True,
        db_index=True,
    )
    user_id = models.PositiveBigIntegerField(
        _("ID usuario"),
        null=True,
        blank=True,
        db_index=True,
    )
    order_id = models.CharField(
        _("ID pedido Lemon Squeezy"),
        max_length=128,
        blank=True,
        default="",
        db_index=True,
    )
    refunded_at = models.DateTimeField(_("reembolsado en"), auto_now_add=True)

    objects = models.Manager()

    if TYPE_CHECKING:
        id: Any

    class Meta:
        verbose_name = _("Registro Reembolso Garantía")
        verbose_name_plural = _("Registros Reembolso Garantía")
        ordering = ["-refunded_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["order_id"],
                condition=~models.Q(order_id=""),
                name="uniq_guarantee_refund_order_id",
            ),
        ]

    def __str__(self) -> str:
        return f"Refund order={self.order_id or 'N/A'} restaurant_id={self.restaurant_id}"

    @staticmethod
    def hash_tax_id(raw_tax_id: str | None) -> str:
        """Devuelve el SHA-256 canónico de un CIF/NIF normalizado en mayúsculas sin separadores."""
        cleaned = re.sub(r"[^A-Z0-9]", "", (raw_tax_id or "").strip().upper())
        if not cleaned:
            return ""
        return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()

    @staticmethod
    def hash_phone(raw_phone: str | None) -> str:
        """Devuelve el SHA-256 canónico de un teléfono normalizado a E.164."""
        raw = (raw_phone or "").strip()
        if not raw:
            return ""
        from utils.m2m_hmac import normalize_e164_phone

        try:
            canonical = normalize_e164_phone(raw)
        except ValueError:
            digits = re.sub(r"\D", "", raw)
            if not digits:
                return ""
            canonical = f"+{digits}"
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# TrialRegistry — Registro inmutable anti-abuso de trials (Sprint 2)
# ---------------------------------------------------------------------------


class TrialRegistryImmutabilityError(ValidationError):
    """Error lanzado al intentar eliminar físicamente un registro de TrialRegistry."""


class TrialRegistryQuerySet(models.QuerySet):
    """QuerySet de TrialRegistry que bloquea cualquier borrado físico masivo."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise TrialRegistryImmutabilityError(
            _("TrialRegistry es inmutable y no puede ser eliminado.")
        )


TrialRegistryManager = models.Manager.from_queryset(TrialRegistryQuerySet)


class TrialRegistry(models.Model):
    """
    Registro inmutable y anonimizado (hashes SHA-256) de uso del trial gratuito.
    Sobrevive a la eliminación de CustomUser/Restaurant para impedir multi-trial
    por re-registro con el mismo CIF/NIF o teléfono E.164.
    """

    tax_id_sha256 = models.CharField(
        _("hash SHA-256 CIF/NIF"),
        max_length=64,
        unique=True,
        null=True,
        blank=True,
    )
    phone_sha256 = models.CharField(
        _("hash SHA-256 teléfono"),
        max_length=64,
        unique=True,
        null=True,
        blank=True,
    )
    first_trial_started_at = models.DateTimeField(
        _("inicio primer trial"),
        auto_now_add=True,
    )
    lemon_squeezy_subscription_id = models.CharField(
        _("ID suscripción Lemon Squeezy"),
        max_length=128,
        blank=True,
        default="",
    )

    objects = TrialRegistryManager()

    if TYPE_CHECKING:
        id: Any

    class Meta:
        verbose_name = _("Registro Inmutable de Trial")
        verbose_name_plural = _("Registros Inmutables de Trial")
        ordering = ["-first_trial_started_at"]

    def __str__(self) -> str:
        return (
            f"TrialRegistry(id={self.pk}, "
            f"sub={self.lemon_squeezy_subscription_id or 'N/A'})"
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        if isinstance(self.tax_id_sha256, str):
            self.tax_id_sha256 = self.tax_id_sha256.strip() or None
        if isinstance(self.phone_sha256, str):
            self.phone_sha256 = self.phone_sha256.strip() or None
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise TrialRegistryImmutabilityError(
            _("TrialRegistry es inmutable y no puede ser eliminado.")
        )

    @staticmethod
    def hash_tax_id(raw_tax_id: str | None) -> str:
        """SHA-256 canónico del CIF/NIF/NIE normalizado."""
        return GuaranteeRefundRegistry.hash_tax_id(raw_tax_id)

    @staticmethod
    def hash_phone(raw_phone: str | None) -> str:
        """SHA-256 canónico del teléfono E.164 normalizado."""
        return GuaranteeRefundRegistry.hash_phone(raw_phone)

    @classmethod
    def has_used_trial(
        cls,
        *,
        tax_id: str | None = None,
        phone: str | None = None,
    ) -> bool:
        """Devuelve True si el CIF/NIF o teléfono ya consta en TrialRegistry."""
        tax_hash = cls.hash_tax_id(tax_id) or None
        phone_hash = cls.hash_phone(phone) or None
        if not tax_hash and not phone_hash:
            return False

        query = Q()
        if tax_hash:
            query |= Q(tax_id_sha256=tax_hash)
        if phone_hash:
            query |= Q(phone_sha256=phone_hash)
        return cls.objects.filter(query).exists()

    @classmethod
    def record_trial(
        cls,
        *,
        tax_id: str | None = None,
        phone: str | None = None,
        subscription_id: str = "",
    ) -> TrialRegistry | None:
        """
        Registra de forma idempotente el inicio de un trial.
        Enriquece registros parciales si el segundo dato llega posteriormente.
        """
        tax_hash = cls.hash_tax_id(tax_id) or None
        phone_hash = cls.hash_phone(phone) or None
        sub_id = (subscription_id or "").strip()[:128]
        if not tax_hash and not phone_hash:
            return None

        by_tax = (
            cls.objects.filter(tax_id_sha256=tax_hash).first()
            if tax_hash
            else None
        )
        by_phone = (
            cls.objects.filter(phone_sha256=phone_hash).first()
            if phone_hash
            else None
        )

        existing = by_tax or by_phone
        if existing is not None:
            update_fields: list[str] = []
            if tax_hash and existing.tax_id_sha256 is None and by_tax is None:
                existing.tax_id_sha256 = tax_hash
                update_fields.append("tax_id_sha256")
            if phone_hash and existing.phone_sha256 is None and by_phone is None:
                existing.phone_sha256 = phone_hash
                update_fields.append("phone_sha256")
            if sub_id and not existing.lemon_squeezy_subscription_id:
                existing.lemon_squeezy_subscription_id = sub_id
                update_fields.append("lemon_squeezy_subscription_id")
            if not update_fields:
                return existing
            try:
                with transaction.atomic():
                    existing.save(update_fields=update_fields)
                return existing
            except IntegrityError:
                pass
        else:
            try:
                with transaction.atomic():
                    return cls.objects.create(
                        tax_id_sha256=tax_hash,
                        phone_sha256=phone_hash,
                        lemon_squeezy_subscription_id=sub_id,
                    )
            except IntegrityError:
                pass

        query = Q()
        if tax_hash:
            query |= Q(tax_id_sha256=tax_hash)
        if phone_hash:
            query |= Q(phone_sha256=phone_hash)
        return cls.objects.filter(query).first()

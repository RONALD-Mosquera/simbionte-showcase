"""
finance/views_baseline.py
-------------------------
Endpoints DRF para Onboarding & Carga Manual Histórica (Últimos 3 Meses).

Rutas bajo `/api/v1/finance/baseline/`:
  - GET  /                   → Ventana 3M hidratada, estado onboarding, KPIs y warnings
  - PUT  /                   → Guardado atómico idempotente (DRAFT | CONFIRMED | QUICK_ESTIMATE)
  - POST /skip/              → Marca onboarding histórico como SKIPPED si estaba PENDING
  - POST /quick-estimate/    → Pre-rellena borrador editable 60s (Camino B)
  - GET  /template/          → Descarga plantilla segura .xlsx generada en RAM
  - POST /import-excel/      → Valida .xlsx en RAM y devuelve preview (0 escrituras en BD)
  - POST /recalculate/       → Recalcula DashboardSnapshot y regenera 4 Nudges Día 1
  - GET/POST /advisor-links/ → Lista y genera Magic Links 72h para gestoría externa
  - POST/DELETE /advisor-links/<id>/[revoke/] → Revoca un Magic Link activo
  - GET/POST /advisor-portal/* → Portal aislado sin cuenta para gestoría (X-Advisor-Token)
  - GET /recovery-status/    → Consulta M2M HMAC/Token interno para n8n (Modo Ciego)
"""

from __future__ import annotations

import hmac
import ipaddress
import logging
import re
import secrets
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import APIView

from ai_core.models import AIEngineConfig
from finance.models import (
    AdvisorBaselineLink,
    BankConnection,
    MonthlyBaselineAuditLog,
    MonthlyFinancialBaseline,
)
from finance.serializers import (
    MonthlyFinancialBaselineSerializer,
    QuickEstimateInputSerializer,
)
from finance.services.baseline_excel import (
    MAX_COMPRESSED_BYTES,
    build_baseline_template_xlsx,
    parse_and_validate_baseline_excel,
)
from finance.services.baseline_service import (
    ALL_ECONOMIC_DECIMAL_FIELDS,
    _q2,
    _to_decimal,
    compute_3m_summary,
    compute_soft_warnings,
    generate_initial_nudges,
    generate_quick_estimate_draft,
    get_target_three_months,
    recalculate_dashboard_snapshot,
    validate_hard_blocks,
    validate_no_pii_payload,
)
from finance.tasks import send_baseline_skipped_webhook_task
from pos_integrations.models import POSConnection
from users.models import Restaurant
from users.permissions import IsOwnerRole, IsProPlan, IsRestaurantOwnerOrReadOnly
from users.throttling import AdvisorMagicLinkThrottle, N8NInternalRateThrottle
from utils.helpers import safe_celery_delay

logger = logging.getLogger("finance.baseline")

_ADVISOR_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_EMAIL_PII_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IBAN_PII_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,26}\b", re.IGNORECASE)
_DNI_NIE_PII_RE = re.compile(r"\b(?:\d{8}[A-HJ-NP-TV-Z]|[XYZ]\d{7}[A-HJ-NP-TV-Z])\b", re.IGNORECASE)
_PHONE_PII_RE = re.compile(r"(?:\+\d{1,3}[\s-]?)?\b[6789]\d{8}\b")



def _get_client_ip(request) -> str | None:
    raw_proxies: Any = getattr(api_settings, "NUM_PROXIES", None)
    num_proxies = raw_proxies if isinstance(raw_proxies, int) else (int(raw_proxies) if raw_proxies else 0)
    candidate = ""
    if num_proxies > 0:
        forwarded = str(request.META.get("HTTP_X_FORWARDED_FOR", "") or "")
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            candidate = parts[-min(num_proxies, len(parts))]
    if not candidate:
        candidate = str(request.META.get("REMOTE_ADDR", "") or "").strip()
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _serialize_state_snapshot(instance: MonthlyFinancialBaseline) -> dict[str, Any]:
    data: dict[str, Any] = {
        "period_year": instance.period_year,
        "period_month": instance.period_month,
        "status": instance.status,
        "source": instance.source,
        "is_deleted": instance.is_deleted,
        "opening_days": instance.opening_days,
    }
    for field in ALL_ECONOMIC_DECIMAL_FIELDS:
        val = getattr(instance, field, None)
        data[field] = str(val) if val is not None else None
    return data


def _build_hydrated_payload(restaurant: Restaurant) -> dict[str, Any]:
    target_months = get_target_three_months()
    period_filters = [(m["period_year"], m["period_month"]) for m in target_months]

    existing_qs = MonthlyFinancialBaseline.objects.filter(
        restaurant=restaurant,
        is_deleted=False,
        period_year__in={y for y, _ in period_filters},
        period_month__in={m for _, m in period_filters},
    )
    by_period: dict[tuple[int, int], MonthlyFinancialBaseline] = {
        (b.period_year, b.period_month): b for b in existing_qs
    }

    hydrated_months: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    orm_rows: list[MonthlyFinancialBaseline] = []

    for meta in target_months:
        key = (meta["period_year"], meta["period_month"])
        obj = by_period.get(key)
        if obj is not None:
            orm_rows.append(obj)
            serialized = MonthlyFinancialBaselineSerializer(obj).data
            serialized["slot"] = meta["slot"]
            serialized["period_key"] = meta["period_key"]
            serialized["label"] = meta["label"]
            serialized["short_label"] = meta["short_label"]
            serialized["exists_in_db"] = True
            hydrated_months.append(serialized)
            warnings.extend(compute_soft_warnings(obj))
        else:
            skeleton: dict[str, Any] = {
                "id": None,
                "slot": meta["slot"],
                "period_year": meta["period_year"],
                "period_month": meta["period_month"],
                "period_key": meta["period_key"],
                "label": meta["label"],
                "short_label": meta["short_label"],
                "exists_in_db": False,
                "data_trust_tier": MonthlyFinancialBaseline.TRUST_TIER_SELF_DECLARED,
                "is_fiscal_auditable": False,
                "status": MonthlyFinancialBaseline.Status.DRAFT,
                "source": MonthlyFinancialBaseline.Source.MANUAL_WEB,
                "is_deleted": False,
                "currency": "EUR",
                "opening_days": 26,
                "confirmed_at": None,
                "total_labor_cost": "0.00",
                "total_opex_cost": "0.00",
                "total_taxes_cost": "0.00",
                "effective_cogs": "0.00",
                "food_cost_ratio": "0.00",
                "labor_cost_ratio": "0.00",
                "prime_cost_ratio": "0.00",
                "gross_margin_pct": "0.00",
                "break_even_monthly": "0.00",
                "break_even_daily": "0.00",
                "net_operating_estimate": "0.00",
            }
            for field in ALL_ECONOMIC_DECIMAL_FIELDS:
                skeleton[field] = None
            hydrated_months.append(skeleton)

    summary = compute_3m_summary(orm_rows)
    return {
        "historical_onboarding_status": restaurant.historical_onboarding_status,
        "historical_onboarding_updated_at": restaurant.historical_onboarding_updated_at,
        "data_trust_tier": MonthlyFinancialBaseline.TRUST_TIER_SELF_DECLARED,
        "is_fiscal_auditable": False,
        "target_months": target_months,
        "months": hydrated_months,
        "summary": summary,
        "warnings": warnings,
    }


def _persist_months_batch(
    *,
    restaurant: Restaurant,
    user,
    months_input: list[dict[str, Any]],
    mode: str,
    file_sha256: str = "",
    source_ip: str | None = None,
) -> tuple[list[MonthlyFinancialBaseline], list[Any]]:
    if not isinstance(months_input, list) or not (1 <= len(months_input) <= 3):
        raise DRFValidationError(
            {"code": "invalid_months_batch", "detail": "months debe ser una lista de entre 1 y 3 meses."}
        )
    if not all(isinstance(m, dict) for m in months_input):
        raise DRFValidationError(
            {"code": "invalid_month_item", "detail": "Cada elemento de 'months' debe ser un objeto JSON válido."}
        )

    target_months = get_target_three_months()
    is_confirm = mode == MonthlyFinancialBaseline.Status.CONFIRMED

    all_errors: list[str] = []
    seen_periods: set[tuple[int, int]] = set()
    for month_dict in months_input:
        row_errors = validate_hard_blocks(month_dict, target_months=target_months, confirm=is_confirm)
        all_errors.extend(row_errors)
        if not row_errors:
            p_tuple = (int(month_dict["period_year"]), int(month_dict["period_month"]))
            if p_tuple in seen_periods:
                all_errors.append(
                    f"Periodo duplicado en la petición: {p_tuple[0]}-{p_tuple[1]:02d}."
                )
            seen_periods.add(p_tuple)

    if all_errors:
        raise DRFValidationError({"code": "validation_error", "errors": all_errors})

    saved_baselines: list[MonthlyFinancialBaseline] = []
    any_confirmed_updated = False
    now = timezone.now()
    sorted_months = sorted(
        months_input,
        key=lambda m: (int(m["period_year"]), int(m["period_month"])),
    )

    with transaction.atomic():
        restaurant = Restaurant.objects.select_for_update().get(pk=restaurant.pk)
        for month_dict in sorted_months:
            p_year = int(month_dict["period_year"])
            p_month = int(month_dict["period_month"])

            existing = (
                MonthlyFinancialBaseline.objects.select_for_update()
                .filter(
                    restaurant=restaurant,
                    period_year=p_year,
                    period_month=p_month,
                )
                .first()
            )

            prev_state = _serialize_state_snapshot(existing) if existing else {}
            was_confirmed = bool(existing and existing.status == MonthlyFinancialBaseline.Status.CONFIRMED)
            if was_confirmed:
                any_confirmed_updated = True

            if existing is None:
                baseline = MonthlyFinancialBaseline(
                    restaurant=restaurant,
                    period_year=p_year,
                    period_month=p_month,
                )
            else:
                baseline = existing

            baseline.is_deleted = False
            baseline.updated_by = user
            baseline.currency = str(month_dict.get("currency") or "EUR")[:3]

            raw_source = month_dict.get("source") or MonthlyFinancialBaseline.Source.MANUAL_WEB
            if raw_source not in MonthlyFinancialBaseline.Source.values:
                raw_source = MonthlyFinancialBaseline.Source.MANUAL_WEB
            baseline.source = raw_source

            if is_confirm:
                baseline.status = MonthlyFinancialBaseline.Status.CONFIRMED
                baseline.confirmed_at = baseline.confirmed_at or now
            else:
                # Si ya estaba confirmado y se guarda un ajuste, mantener CONFIRMED
                baseline.status = (
                    MonthlyFinancialBaseline.Status.CONFIRMED
                    if was_confirmed
                    else MonthlyFinancialBaseline.Status.DRAFT
                )

            if "opening_days" in month_dict and month_dict["opening_days"] is not None:
                baseline.opening_days = int(month_dict["opening_days"])

            for field in ALL_ECONOMIC_DECIMAL_FIELDS:
                if field in month_dict:
                    dec_val = _to_decimal(month_dict[field])
                    setattr(baseline, field, _q2(dec_val) if dec_val is not None else None)

            # Blindaje explícito en save() también garantizado por el modelo
            baseline.data_trust_tier = MonthlyFinancialBaseline.TRUST_TIER_SELF_DECLARED
            baseline.is_fiscal_auditable = False
            baseline.save()
            saved_baselines.append(baseline)

            if existing is None:
                action = MonthlyBaselineAuditLog.Action.CREATED
            elif was_confirmed:
                action = MonthlyBaselineAuditLog.Action.UPDATED_AFTER_CONFIRM
            elif is_confirm:
                action = MonthlyBaselineAuditLog.Action.CONFIRMED
            elif raw_source == MonthlyFinancialBaseline.Source.EXCEL_IMPORT or file_sha256:
                action = MonthlyBaselineAuditLog.Action.EXCEL_IMPORTED
            else:
                action = MonthlyBaselineAuditLog.Action.DRAFT_SAVED

            MonthlyBaselineAuditLog.objects.create(
                baseline=baseline,
                restaurant=restaurant,
                action=action,
                actor_user=user,
                actor_role=getattr(user, "role", "") or "",
                source_ip=source_ip,
                file_sha256=(file_sha256 or "")[:64],
                previous_state=prev_state,
                new_state=_serialize_state_snapshot(baseline),
            )

        nudges: list[Any] = []
        if is_confirm or any_confirmed_updated:
            if is_confirm:
                restaurant.historical_onboarding_status = Restaurant.HistoricalOnboardingStatus.COMPLETED
                restaurant.historical_onboarding_updated_at = now
                restaurant.save(
                    update_fields=["historical_onboarding_status", "historical_onboarding_updated_at"]
                )
            confirmed_all = list(
                MonthlyFinancialBaseline.objects.filter(
                    restaurant=restaurant,
                    status=MonthlyFinancialBaseline.Status.CONFIRMED,
                    is_deleted=False,
                ).order_by("period_year", "period_month")
            )
            if confirmed_all:
                recalculate_dashboard_snapshot(restaurant, confirmed_all)
                nudges = generate_initial_nudges(restaurant, confirmed_all)

    return saved_baselines, nudges


class BaselineDetailUpdateView(APIView):
    """
    GET /api/v1/finance/baseline/
    PUT /api/v1/finance/baseline/
    """

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated(), IsRestaurantOwnerOrReadOnly(), IsProPlan()]
        return [permissions.IsAuthenticated(), IsOwnerRole(), IsProPlan()]

    def get(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return Response(_build_hydrated_payload(restaurant), status=status.HTTP_200_OK)

    def put(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        validate_no_pii_payload(request.data)
        if not isinstance(request.data, dict):
            return Response(
                {"code": "invalid_payload", "detail": "El cuerpo JSON debe ser un objeto."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        mode = str(request.data.get("mode") or MonthlyFinancialBaseline.Status.DRAFT).upper()
        file_sha256 = str(request.data.get("file_sha256") or "").strip()
        source_ip = _get_client_ip(request)

        if mode == "QUICK_ESTIMATE":
            qe_serializer = QuickEstimateInputSerializer(data=request.data)
            qe_serializer.is_valid(raise_exception=True)
            months_input = generate_quick_estimate_draft(
                restaurant,
                avg_monthly_sales=qe_serializer.validated_data["avg_monthly_sales"],
                staff_count=qe_serializer.validated_data["staff_count"],
            )
            effective_mode = MonthlyFinancialBaseline.Status.DRAFT
        else:
            if mode not in (
                MonthlyFinancialBaseline.Status.DRAFT,
                MonthlyFinancialBaseline.Status.CONFIRMED,
            ):
                return Response(
                    {"code": "invalid_mode", "detail": "mode debe ser DRAFT, CONFIRMED o QUICK_ESTIMATE."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            months_input = request.data.get("months")
            if not isinstance(months_input, list) or not (1 <= len(months_input) <= 3):
                return Response(
                    {
                        "code": "months_required",
                        "detail": "Debes enviar una lista de entre 1 y 3 meses en 'months'.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not all(isinstance(m, dict) for m in months_input):
                return Response(
                    {
                        "code": "invalid_month_item",
                        "detail": "Cada elemento de 'months' debe ser un objeto JSON válido.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            effective_mode = mode

        _, nudges = _persist_months_batch(
            restaurant=restaurant,
            user=request.user,
            months_input=months_input,
            mode=effective_mode,
            file_sha256=file_sha256,
            source_ip=source_ip,
        )

        payload = _build_hydrated_payload(restaurant)
        payload["nudges_generated"] = [
            {
                "id": n.id,
                "type": n.type,
                "severity": n.severity,
                "title": n.title,
                "description": n.description,
                "action_suggestion": n.action_suggestion,
            }
            for n in nudges
        ]
        return Response(payload, status=status.HTTP_200_OK)


class BaselineSkipView(APIView):
    """POST /api/v1/finance/baseline/skip/"""

    permission_classes = [permissions.IsAuthenticated, IsOwnerRole, IsProPlan]

    def post(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        now = timezone.now()
        with transaction.atomic():
            locked = Restaurant.objects.select_for_update().select_related("owner").get(pk=restaurant.pk)
            if locked.historical_onboarding_status == Restaurant.HistoricalOnboardingStatus.PENDING:
                locked.historical_onboarding_status = Restaurant.HistoricalOnboardingStatus.SKIPPED
                locked.historical_onboarding_updated_at = now
                locked.save(
                    update_fields=["historical_onboarding_status", "historical_onboarding_updated_at"]
                )

                webhook_url = (getattr(settings, "N8N_BASELINE_SKIP_WEBHOOK_URL", "") or "").strip()
                ai_cfg = AIEngineConfig.objects.filter(restaurant=locked).first()
                notify_whatsapp = ai_cfg.notify_via_whatsapp if ai_cfg is not None else False
                owner = getattr(locked, "owner", None)
                owner_phone = (getattr(owner, "phone", "") or "").strip() if owner is not None else ""

                if webhook_url and notify_whatsapp and owner_phone:
                    skipped_iso = now.isoformat()
                    rid = locked.id
                    transaction.on_commit(
                        lambda r_id=rid, ts=skipped_iso: safe_celery_delay(
                            send_baseline_skipped_webhook_task, r_id, ts
                        )
                    )
            restaurant = locked

        return Response(
            {
                "historical_onboarding_status": restaurant.historical_onboarding_status,
                "historical_onboarding_updated_at": restaurant.historical_onboarding_updated_at,
            },
            status=status.HTTP_200_OK,
        )


class BaselineQuickEstimateView(APIView):
    """POST /api/v1/finance/baseline/quick-estimate/"""

    permission_classes = [permissions.IsAuthenticated, IsOwnerRole, IsProPlan]

    def post(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        validate_no_pii_payload(request.data)
        serializer = QuickEstimateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        drafts = generate_quick_estimate_draft(
            restaurant,
            avg_monthly_sales=serializer.validated_data["avg_monthly_sales"],
            staff_count=serializer.validated_data["staff_count"],
        )

        _persist_months_batch(
            restaurant=restaurant,
            user=request.user,
            months_input=drafts,
            mode=MonthlyFinancialBaseline.Status.DRAFT,
            source_ip=_get_client_ip(request),
        )

        payload = _build_hydrated_payload(restaurant)
        return Response(payload, status=status.HTTP_200_OK)


class BaselineTemplateDownloadView(APIView):
    """GET /api/v1/finance/baseline/template/"""

    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def get(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        hydrated = _build_hydrated_payload(restaurant)
        months_for_excel = [m for m in hydrated["months"] if m.get("exists_in_db")]
        xlsx_bytes = build_baseline_template_xlsx(restaurant, months_for_excel)

        response = HttpResponse(
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="simbionte_historico_3_meses.xlsx"'
        response["X-Content-Type-Options"] = "nosniff"
        return response


class BaselineImportExcelView(APIView):
    """
    POST /api/v1/finance/baseline/import-excel/
    Valida y parsea en RAM el .xlsx devolviendo preview sin escribir en BD.
    """

    permission_classes = [permissions.IsAuthenticated, IsOwnerRole, IsProPlan]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        file_obj = request.FILES.get("file")
        if not file_obj:
            return Response(
                {"code": "missing_file", "detail": "Debes adjuntar un archivo .xlsx en el campo 'file'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        file_size = getattr(file_obj, "size", None)
        if isinstance(file_size, int) and file_size > MAX_COMPRESSED_BYTES:
            return Response(
                {
                    "code": "file_too_large",
                    "detail": "El archivo supera el límite máximo permitido de 2 MB.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        preview = parse_and_validate_baseline_excel(file_obj, get_target_three_months())
        return Response(preview, status=status.HTTP_200_OK)


class BaselineRecalculateView(APIView):
    """POST /api/v1/finance/baseline/recalculate/"""

    permission_classes = [permissions.IsAuthenticated, IsOwnerRole, IsProPlan]

    def post(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        confirmed = list(
            MonthlyFinancialBaseline.objects.filter(
                restaurant=restaurant,
                status=MonthlyFinancialBaseline.Status.CONFIRMED,
                is_deleted=False,
            ).order_by("period_year", "period_month")
        )
        if not confirmed:
            return Response(
                {
                    "code": "no_confirmed_baseline",
                    "detail": "No hay meses confirmados para recalcular.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        snapshot = recalculate_dashboard_snapshot(restaurant, confirmed)
        nudges = generate_initial_nudges(restaurant, confirmed)

        return Response(
            {
                "status": "recalculated",
                "snapshot_id": snapshot.id if snapshot else None,
                "summary": compute_3m_summary(confirmed),
                "nudges_count": len(nudges),
                "nudges": [
                    {
                        "id": n.id,
                        "type": n.type,
                        "severity": n.severity,
                        "title": n.title,
                    }
                    for n in nudges
                ],
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# FASE 2 — HITO 1: Magic Link Temporal para Gestoría (72h, Uso Único)
# ---------------------------------------------------------------------------

def _serialize_advisor_link(link: AdvisorBaselineLink, *, now=None) -> dict[str, Any]:
    now = now or timezone.now()
    effective_status = link.status
    if effective_status == AdvisorBaselineLink.Status.ACTIVE and link.expires_at <= now:
        effective_status = AdvisorBaselineLink.Status.EXPIRED
    return {
        "id": str(link.id),
        "advisor_label": link.advisor_label,
        "status": effective_status,
        "created_at": link.created_at,
        "expires_at": link.expires_at,
        "used_at": link.used_at,
        "revoked_at": link.revoked_at,
    }


def _validate_advisor_label(raw_label: Any) -> str:
    if raw_label is None:
        return ""
    if not isinstance(raw_label, str):
        raise DRFValidationError(
            {"code": "invalid_advisor_label", "detail": "advisor_label debe ser una cadena de texto."}
        )
    cleaned = raw_label.strip()
    if len(cleaned) > 120:
        raise DRFValidationError(
            {"code": "advisor_label_too_long", "detail": "advisor_label no puede superar 120 caracteres."}
        )
    if (
        _EMAIL_PII_RE.search(cleaned)
        or _IBAN_PII_RE.search(cleaned)
        or _DNI_NIE_PII_RE.search(cleaned)
        or _PHONE_PII_RE.search(cleaned)
    ):
        raise DRFValidationError(
            {
                "code": "pii_forbidden",
                "detail": "La etiqueta de gestoría no puede contener emails, teléfonos, DNI/NIE ni IBAN.",
            }
        )
    return cleaned


class AdvisorBaselineLinkListCreateView(APIView):
    """
    GET  /api/v1/finance/baseline/advisor-links/
    POST /api/v1/finance/baseline/advisor-links/
    """

    permission_classes = [permissions.IsAuthenticated, IsOwnerRole, IsProPlan]

    def get(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        now = timezone.now()
        links = AdvisorBaselineLink.objects.filter(restaurant=restaurant).order_by("-created_at")[:20]
        return Response(
            {"links": [_serialize_advisor_link(link, now=now) for link in links]},
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        validate_no_pii_payload(request.data)
        if not isinstance(request.data, dict):
            return Response(
                {"code": "invalid_payload", "detail": "El cuerpo JSON debe ser un objeto."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        advisor_label = _validate_advisor_label(request.data.get("advisor_label", ""))

        now = timezone.now()
        with transaction.atomic():
            locked_restaurant = Restaurant.objects.select_for_update().get(pk=restaurant.pk)
            recent_count = AdvisorBaselineLink.objects.filter(
                restaurant=locked_restaurant,
                created_at__gte=now - timedelta(hours=24),
            ).count()
            if recent_count >= 5:
                return Response(
                    {
                        "code": "advisor_link_rate_limit",
                        "detail": "Has alcanzado el máximo de 5 enlaces generados en las últimas 24 horas.",
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

            AdvisorBaselineLink.objects.filter(
                restaurant=locked_restaurant,
                status=AdvisorBaselineLink.Status.ACTIVE,
            ).update(
                status=AdvisorBaselineLink.Status.REVOKED,
                revoked_at=now,
            )

            raw_token = secrets.token_urlsafe(32)
            token_hash = AdvisorBaselineLink.hash_token(raw_token)
            expires_at = now + timedelta(hours=72)

            link = AdvisorBaselineLink.objects.create(
                restaurant=locked_restaurant,
                created_by=request.user,
                advisor_label=advisor_label,
                token_hash=token_hash,
                status=AdvisorBaselineLink.Status.ACTIVE,
                expires_at=expires_at,
            )

        frontend_url = (
            getattr(settings, "FRONTEND_APP_URL", "http://localhost:3000") or "http://localhost:3000"
        ).rstrip("/")
        response_data = _serialize_advisor_link(link, now=now)
        response_data["token"] = raw_token
        response_data["advisor_url"] = f"{frontend_url}/advisor/baseline/{raw_token}"
        return Response(response_data, status=status.HTTP_201_CREATED)


class AdvisorBaselineLinkRevokeView(APIView):
    """
    POST   /api/v1/finance/baseline/advisor-links/<uuid:link_id>/revoke/
    DELETE /api/v1/finance/baseline/advisor-links/<uuid:link_id>/
    """

    permission_classes = [permissions.IsAuthenticated, IsOwnerRole, IsProPlan]

    def _revoke(self, request, link_id):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        now = timezone.now()
        with transaction.atomic():
            link = (
                AdvisorBaselineLink.objects.select_for_update()
                .filter(id=link_id, restaurant=restaurant)
                .first()
            )
            if link is None:
                return Response(
                    {"code": "not_found", "detail": "Enlace de gestoría no encontrado."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            if link.status == AdvisorBaselineLink.Status.ACTIVE:
                if link.expires_at <= now:
                    link.status = AdvisorBaselineLink.Status.EXPIRED
                    link.save(update_fields=["status"])
                else:
                    link.status = AdvisorBaselineLink.Status.REVOKED
                    link.revoked_at = now
                    link.save(update_fields=["status", "revoked_at"])

        return Response(_serialize_advisor_link(link, now=now), status=status.HTTP_200_OK)

    def post(self, request, link_id):
        return self._revoke(request, link_id)

    def delete(self, request, link_id):
        return self._revoke(request, link_id)


class AdvisorPortalBaseView(APIView):
    """
    Base aislada para el Portal de Gestoría (sin JWT ni cookies de sesión).
    Garantiza headers de seguridad anti-caché, anti-referrer y anti-indexación
    en TODAS las respuestas (incluyendo 410, 400, 409 y 429).
    """

    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [AdvisorMagicLinkThrottle]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response["Pragma"] = "no-cache"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response

    @staticmethod
    def _unavailable_response() -> Response:
        return Response(
            {
                "error": "El enlace no es válido, ha expirado o ya ha sido utilizado.",
                "code": "advisor_link_unavailable",
            },
            status=status.HTTP_410_GONE,
        )

    def _resolve_active_link(self, request, *, lock: bool = False) -> AdvisorBaselineLink | None:
        raw_token = (request.headers.get("X-Advisor-Token") or "").strip()
        if not raw_token or not _ADVISOR_TOKEN_RE.match(raw_token):
            return None

        token_hash = AdvisorBaselineLink.hash_token(raw_token)
        qs = AdvisorBaselineLink.objects.select_related("restaurant")
        if lock:
            qs = qs.select_for_update()

        link = qs.filter(token_hash=token_hash).first()
        if link is None:
            return None

        now = timezone.now()
        if link.status != AdvisorBaselineLink.Status.ACTIVE:
            return None
        if link.expires_at <= now:
            return None
        return link


class AdvisorPortalSessionView(AdvisorPortalBaseView):
    """GET /api/v1/finance/baseline/advisor-portal/session/"""

    def get(self, request):
        link = self._resolve_active_link(request, lock=False)
        if link is None:
            return self._unavailable_response()

        target_months = get_target_three_months()
        empty_months: list[dict[str, Any]] = []
        for meta in target_months:
            skeleton: dict[str, Any] = {
                "id": None,
                "slot": meta["slot"],
                "period_year": meta["period_year"],
                "period_month": meta["period_month"],
                "period_key": meta["period_key"],
                "label": meta["label"],
                "short_label": meta["short_label"],
                "exists_in_db": False,
                "currency": "EUR",
                "opening_days": 26,
            }
            for field in ALL_ECONOMIC_DECIMAL_FIELDS:
                skeleton[field] = None
            empty_months.append(skeleton)

        return Response(
            {
                "restaurant_display_name": link.restaurant.name,
                "advisor_label": link.advisor_label,
                "expires_at": link.expires_at,
                "currency": "EUR",
                "target_months": target_months,
                "months": empty_months,
            },
            status=status.HTTP_200_OK,
        )


class AdvisorPortalTemplateView(AdvisorPortalBaseView):
    """GET /api/v1/finance/baseline/advisor-portal/template/"""

    def get(self, request):
        link = self._resolve_active_link(request, lock=False)
        if link is None:
            return self._unavailable_response()

        # Zero-Data-Leak: plantilla completamente vacía sin datos previos del restaurante
        xlsx_bytes = build_baseline_template_xlsx(link.restaurant, [])
        response = HttpResponse(
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="simbionte_plantilla_gestoria_3m.xlsx"'
        response["X-Content-Type-Options"] = "nosniff"
        return response


class AdvisorPortalImportExcelView(AdvisorPortalBaseView):
    """POST /api/v1/finance/baseline/advisor-portal/import-excel/"""

    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        link = self._resolve_active_link(request, lock=False)
        if link is None:
            return self._unavailable_response()

        file_obj = request.FILES.get("file")
        if not file_obj:
            return Response(
                {"code": "missing_file", "detail": "Debes adjuntar un archivo .xlsx en el campo 'file'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        file_size = getattr(file_obj, "size", None)
        if isinstance(file_size, int) and file_size > MAX_COMPRESSED_BYTES:
            return Response(
                {
                    "code": "file_too_large",
                    "detail": "El archivo supera el límite máximo permitido de 2 MB.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        preview = parse_and_validate_baseline_excel(file_obj, get_target_three_months())
        return Response(preview, status=status.HTTP_200_OK)


class AdvisorPortalSubmitView(AdvisorPortalBaseView):
    """POST /api/v1/finance/baseline/advisor-portal/submit/"""

    def post(self, request):
        if self._resolve_active_link(request, lock=False) is None:
            return self._unavailable_response()

        validate_no_pii_payload(request.data)
        if not isinstance(request.data, dict):
            return Response(
                {"code": "invalid_payload", "detail": "El cuerpo JSON debe ser un objeto."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        months_input = request.data.get("months")
        if not isinstance(months_input, list) or not (1 <= len(months_input) <= 3):
            return Response(
                {
                    "code": "months_required",
                    "detail": "Debes enviar una lista de entre 1 y 3 meses en 'months'.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not all(isinstance(m, dict) for m in months_input):
            return Response(
                {
                    "code": "invalid_month_item",
                    "detail": "Cada elemento de 'months' debe ser un objeto JSON válido.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        file_sha256 = str(request.data.get("file_sha256") or "").strip()
        if file_sha256 and not _SHA256_HEX_RE.match(file_sha256):
            return Response(
                {
                    "code": "invalid_file_sha256",
                    "detail": "file_sha256 debe ser un hash hexadecimal SHA-256 válido de 64 caracteres.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_months = get_target_three_months()
        all_errors: list[str] = []
        seen_periods: set[tuple[int, int]] = set()
        for month_dict in months_input:
            row_errors = validate_hard_blocks(month_dict, target_months=target_months, confirm=False)
            all_errors.extend(row_errors)
            if not row_errors:
                p_tuple = (int(month_dict["period_year"]), int(month_dict["period_month"]))
                if p_tuple in seen_periods:
                    all_errors.append(
                        f"Periodo duplicado en la petición: {p_tuple[0]}-{p_tuple[1]:02d}."
                    )
                seen_periods.add(p_tuple)

        if all_errors:
            return Response(
                {"code": "validation_error", "errors": all_errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        has_positive_sales = any(
            (_to_decimal(m.get("total_sales")) or Decimal("0.00")) > Decimal("0.00")
            for m in months_input
        )
        if not has_positive_sales:
            return Response(
                {
                    "code": "sales_required",
                    "errors": [
                        "Debes introducir ventas netas totales (total_sales > 0) en al menos un mes para enviar."
                    ],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        source_ip = _get_client_ip(request)
        now = timezone.now()

        with transaction.atomic():
            link = self._resolve_active_link(request, lock=True)
            if link is None:
                return self._unavailable_response()

            restaurant = Restaurant.objects.select_for_update().get(pk=link.restaurant.pk)
            period_pairs = [(int(m["period_year"]), int(m["period_month"])) for m in months_input]
            existing_rows = {
                (b.period_year, b.period_month): b
                for b in MonthlyFinancialBaseline.objects.select_for_update().filter(
                    restaurant=restaurant,
                    period_year__in={y for y, _ in period_pairs},
                    period_month__in={m for _, m in period_pairs},
                )
            }

            # Protección anti-sobrescritura: si algún periodo enviado ya está CONFIRMED, 409 sin consumir enlace
            for pair in period_pairs:
                existing_obj = existing_rows.get(pair)
                if (
                    existing_obj is not None
                    and not existing_obj.is_deleted
                    and existing_obj.status == MonthlyFinancialBaseline.Status.CONFIRMED
                ):
                    return Response(
                        {
                            "code": "confirmed_baseline_conflict",
                            "detail": (
                                f"El periodo {pair[0]}-{pair[1]:02d} ya fue confirmado por el propietario "
                                "y no puede sobrescribirse desde el enlace externo."
                            ),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

            has_any_confirmed = MonthlyFinancialBaseline.objects.filter(
                restaurant=restaurant,
                status=MonthlyFinancialBaseline.Status.CONFIRMED,
                is_deleted=False,
            ).exists()
            should_auto_confirm = (
                not has_any_confirmed
                and restaurant.historical_onboarding_status
                in (
                    Restaurant.HistoricalOnboardingStatus.PENDING,
                    Restaurant.HistoricalOnboardingStatus.SKIPPED,
                )
            )

            confirmed_any_row = False
            for month_dict in months_input:
                p_year = int(month_dict["period_year"])
                p_month = int(month_dict["period_month"])
                existing_obj = existing_rows.get((p_year, p_month))
                prev_state = _serialize_state_snapshot(existing_obj) if existing_obj else {}

                if existing_obj is None:
                    baseline = MonthlyFinancialBaseline(
                        restaurant=restaurant,
                        period_year=p_year,
                        period_month=p_month,
                    )
                else:
                    baseline = existing_obj

                baseline.is_deleted = False
                baseline.updated_by = None
                baseline.currency = str(month_dict.get("currency") or "EUR")[:3]
                baseline.source = MonthlyFinancialBaseline.Source.ADVISOR_MAGIC_LINK

                if "opening_days" in month_dict and month_dict["opening_days"] is not None:
                    baseline.opening_days = int(month_dict["opening_days"])

                for field in ALL_ECONOMIC_DECIMAL_FIELDS:
                    if field in month_dict:
                        dec_val = _to_decimal(month_dict[field])
                        setattr(baseline, field, _q2(dec_val) if dec_val is not None else None)

                row_sales = _to_decimal(month_dict.get("total_sales")) or Decimal("0.00")
                if should_auto_confirm and row_sales > Decimal("0.00"):
                    baseline.status = MonthlyFinancialBaseline.Status.CONFIRMED
                    baseline.confirmed_at = baseline.confirmed_at or now
                    confirmed_any_row = True
                else:
                    baseline.status = MonthlyFinancialBaseline.Status.DRAFT

                baseline.data_trust_tier = MonthlyFinancialBaseline.TRUST_TIER_SELF_DECLARED
                baseline.is_fiscal_auditable = False
                baseline.save()

                MonthlyBaselineAuditLog.objects.create(
                    baseline=baseline,
                    restaurant=restaurant,
                    action=MonthlyBaselineAuditLog.Action.ADVISOR_SUBMITTED,
                    actor_user=None,
                    actor_role="EXTERNAL_ADVISOR",
                    source_ip=source_ip,
                    file_sha256=file_sha256[:64],
                    previous_state=prev_state,
                    new_state=_serialize_state_snapshot(baseline),
                )

            if confirmed_any_row:
                restaurant.historical_onboarding_status = Restaurant.HistoricalOnboardingStatus.COMPLETED
                restaurant.historical_onboarding_updated_at = now
                restaurant.save(
                    update_fields=["historical_onboarding_status", "historical_onboarding_updated_at"]
                )
                confirmed_all = list(
                    MonthlyFinancialBaseline.objects.filter(
                        restaurant=restaurant,
                        status=MonthlyFinancialBaseline.Status.CONFIRMED,
                        is_deleted=False,
                    ).order_by("period_year", "period_month")
                )
                if confirmed_all:
                    recalculate_dashboard_snapshot(restaurant, confirmed_all)
                    generate_initial_nudges(restaurant, confirmed_all)

            link.status = AdvisorBaselineLink.Status.SUBMITTED
            link.used_at = now
            link.save(update_fields=["status", "used_at"])

        return Response(
            {
                "status": "submitted",
                "submitted_at": link.used_at.isoformat(),
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# FASE 2 — HITO 2: Consulta M2M de Modo Ciego para n8n
# ---------------------------------------------------------------------------

class BaselineRecoveryStatusView(APIView):
    """
    GET /api/v1/finance/baseline/recovery-status/?restaurant_id=<id>
    Endpoint M2M autenticado con X-Internal-Service-Token (fail-closed).
    """

    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [N8NInternalRateThrottle]

    def get(self, request):
        expected_token = (getattr(settings, "N8N_INTERNAL_API_TOKEN", "") or "").strip()
        provided_token = (request.headers.get("X-Internal-Service-Token") or "").strip()
        if (
            not expected_token
            or not provided_token
            or not hmac.compare_digest(expected_token.encode("utf-8"), provided_token.encode("utf-8"))
        ):
            return Response(
                {"error": "Unauthorized internal service request.", "code": "unauthorized"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        raw_rid = (request.query_params.get("restaurant_id") or "").strip()
        try:
            restaurant_id = int(raw_rid)
            if restaurant_id <= 0:
                raise ValueError("non-positive")
        except (TypeError, ValueError):
            return Response(
                {"code": "invalid_restaurant_id", "detail": "restaurant_id debe ser un entero positivo."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        restaurant = Restaurant.objects.select_related("owner").filter(pk=restaurant_id).first()
        if restaurant is None:
            return Response(
                {"code": "restaurant_not_found", "detail": "Restaurante no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )

        has_confirmed_baseline = MonthlyFinancialBaseline.objects.filter(
            restaurant=restaurant,
            status=MonthlyFinancialBaseline.Status.CONFIRMED,
            is_deleted=False,
        ).exists()
        has_bank_connection = BankConnection.objects.filter(
            restaurant=restaurant,
            is_active=True,
            status=BankConnection.Status.LINKED,
        ).exists()
        has_pos_connection = False
        owner_id = getattr(restaurant, "owner_id", None)
        if owner_id:
            has_pos_connection = (
                POSConnection.objects.filter(user_id=owner_id, is_active=True)
                .exclude(sync_status=POSConnection.SyncStatus.FAILED)
                .exists()
            )

        is_blind_mode = not (has_confirmed_baseline or has_bank_connection or has_pos_connection)

        ai_cfg = AIEngineConfig.objects.filter(restaurant=restaurant).first()
        notify_whatsapp = ai_cfg.notify_via_whatsapp if ai_cfg is not None else False
        owner = getattr(restaurant, "owner", None)
        owner_phone = (getattr(owner, "phone", "") or "").strip() if owner is not None else ""
        should_nudge = bool(is_blind_mode and notify_whatsapp and owner_phone)

        if has_confirmed_baseline:
            reason = "baseline_confirmed"
        elif has_bank_connection:
            reason = "bank_connected"
        elif has_pos_connection:
            reason = "pos_connected"
        elif not notify_whatsapp:
            reason = "whatsapp_opt_out"
        elif not owner_phone:
            reason = "missing_whatsapp_phone"
        else:
            reason = "blind_mode_active"

        return Response(
            {
                "restaurant_id": restaurant.id,
                "restaurant_name": restaurant.name,
                "is_blind_mode": is_blind_mode,
                "should_nudge": should_nudge,
                "has_confirmed_baseline": has_confirmed_baseline,
                "has_bank_connection": has_bank_connection,
                "has_pos_connection": has_pos_connection,
                "historical_onboarding_status": restaurant.historical_onboarding_status,
                "checked_at": timezone.now().isoformat(),
                "reason": reason,
            },
            status=status.HTTP_200_OK,
        )


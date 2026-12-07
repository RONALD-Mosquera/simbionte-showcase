"""
ai_core/views.py
-----------------
Vistas del Motor Analítico de Simbionte (ai_core).

Mantiene exclusivamente los endpoints de inteligencia de negocio:
  - DashboardKPIView: KPIs financieros (Labor cost %, Food cost %, compras, alertas)
  - DashboardMetricsView: Métricas del dashboard (márgenes, ahorros)
  - AlertViewSet: Alertas y nudges prescriptivos de IA
  - GamificationMetricsView: Rachas de actividad y badges de gamificación

Toda la operativa financiera (facturas, inventario, conciliación y Open Banking)
reside canónicamente en la app 'finance'.
"""

from __future__ import annotations

import csv
import datetime
import io
import json
from datetime import timedelta
from decimal import Decimal
from typing import Any, ClassVar, cast
from zoneinfo import ZoneInfo

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import permissions, status, views, viewsets
from rest_framework.decorators import action
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from finance.models import Alert, Invoice, LaborCost, MonthlyFinancialBaseline
from finance.services.baseline_service import compute_3m_summary
from pos_integrations.services import UnifiedPOSQueryService
from users.permissions import (
    IsActivePaidPlan,
    IsAdminSimbionteRole,
    IsProPlan,
    IsRestaurantOwnerOrReadOnly,
)
from users.throttling import CFOChatRateThrottle
from utils.helpers import CSVExportRenderer, sanitize_csv_cell

from .serializers import AlertSerializer, CFOChatRequestSerializer
from .services.cfo_tools import filter_alerts_for_role, normalize_actor_role
from .services.llm_agent import (
    CFOLLMAgent,
    ChatMessage,
    MessageRole,
    SimulationNotAllowed,
)
from .services.llm_client import LLMProviderError
from .services.metrics_service import MetricsService
from .services.rag_service import TenantIsolationError
from .services.token_budget import AIBudgetExceededError

# ---------------------------------------------------------------------------
# Dashboard de Métricas y KPIs
# ---------------------------------------------------------------------------

def _build_dashboard_payload(restaurant: Any, role: str) -> dict[str, Any]:
    """Construye métricas del dashboard y alertas activas aplicando redacción RBAC para STAFF."""
    metrics = MetricsService.get_dashboard_metrics(restaurant)

    alerts = filter_alerts_for_role(
        Alert.objects.filter(
            restaurant=restaurant,
            is_dismissed=False,
        ),
        role,
    ).order_by("-created_at")
    alert_serializer = AlertSerializer(alerts, many=True)

    if role == "STAFF":
        if metrics.get("data_origin") == "SELF_DECLARED_BASELINE":
            metrics["data_source"] = "none"
            metrics["data_origin"] = "NONE"
        for sensitive_key in (
            "cash_balance",
            "labor_cost",
            "prime_cost",
            "aeat_weekly_reserve",
            "weekly_savings",
            "break_even_daily",
            "gross_margin",
            "gross_margin_trend",
            "food_cost",
            "food_cost_trend",
            "avg_monthly_sales",
            "fiscal_health_score",
        ):
            metrics[sensitive_key] = None
        metrics["recent_activity"] = []

    metrics["alerts"] = alert_serializer.data
    return metrics


class DashboardMetricsView(views.APIView):
    """GET /api/v1/dashboard/dashboard/ o /api/ai_core/dashboard/ — Métricas analíticas."""
    permission_classes = [permissions.IsAuthenticated, IsProPlan]

    def get(self, request):
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response({
                "gross_margin": 0.0,
                "gross_margin_trend": 0.0,
                "food_cost": 0.0,
                "food_cost_target": 30.0,
                "food_cost_trend": 0.0,
                "labor_cost": 0.0,
                "prime_cost": 0.0,
                "avg_monthly_sales": 0.0,
                "break_even_daily": 0.0,
                "aeat_weekly_reserve": 0.0,
                "weekly_savings": 0.0,
                "cash_balance": 0.0,
                "pos_sales_today": 0.0,
                "fiscal_health_score": None,
                "data_source": "none",
                "data_origin": "NONE",
                "historical_onboarding_status": "PENDING",
                "recent_activity": [],
                "alerts": [],
            })

        role = normalize_actor_role(getattr(request.user, "role", None))
        return Response(_build_dashboard_payload(restaurant, role))


class DashboardReportExportView(views.APIView):
    """
    GET /api/v1/dashboard/export-report/
    Exporta el informe ejecutivo del restaurante (métricas + alertas activas) en CSV o JSON.
    Bloqueado durante el trial inicial de 7 días (HTTP 403 `trial_export_locked`).
    """

    permission_classes: ClassVar[list[Any]] = [
        permissions.IsAuthenticated,
        IsProPlan,
        IsActivePaidPlan,
    ]
    renderer_classes: ClassVar[list[Any]] = [JSONRenderer, CSVExportRenderer]

    def get(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "No hay restaurante asociado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        explicit_format = str(
            request.query_params.get("export_format")
            or request.query_params.get("format")
            or ""
        ).strip().lower()
        if explicit_format:
            if explicit_format not in ("csv", "json"):
                return Response(
                    {
                        "code": "unsupported_export_format",
                        "detail": "Formato no soportado. Usa csv o json.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            requested_format = explicit_format
        else:
            accept_header = str(request.META.get("HTTP_ACCEPT") or "").lower()
            accepted_fmt = getattr(getattr(request, "accepted_renderer", None), "format", None)
            if (
                accepted_fmt == "json"
                and "application/json" in accept_header
                and "*/*" not in accept_header
            ):
                requested_format = "json"
            else:
                requested_format = "csv"

        role = normalize_actor_role(getattr(request.user, "role", None))
        payload = _build_dashboard_payload(restaurant, role)

        if requested_format == "json":
            report_data = {
                "restaurant_id": restaurant.id,
                "restaurant_name": restaurant.name,
                "generated_at": timezone.now().isoformat(),
                "metrics": {k: v for k, v in payload.items() if k != "alerts"},
                "alerts": payload.get("alerts", []),
            }
            response = HttpResponse(
                json.dumps(report_data, ensure_ascii=False, indent=2, default=str),
                content_type="application/json; charset=utf-8",
            )
            response["Content-Disposition"] = 'attachment; filename="informe_ejecutivo.json"'
            return response

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["section", "key", "severity", "title", "value", "detail"])
        for key, value in payload.items():
            if key in ("alerts", "recent_activity"):
                continue
            writer.writerow([
                "metric",
                sanitize_csv_cell(key),
                "",
                "",
                sanitize_csv_cell(value),
                "",
            ])
        for alert in payload.get("alerts", []):
            writer.writerow([
                "alert",
                sanitize_csv_cell(alert.get("type")),
                sanitize_csv_cell(alert.get("severity")),
                sanitize_csv_cell(alert.get("title")),
                sanitize_csv_cell(alert.get("action_suggestion")),
                sanitize_csv_cell(alert.get("description")),
            ])

        response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="informe_ejecutivo.csv"'
        return response


class DashboardKPIView(views.APIView):
    """GET /api/v1/dashboard/kpis/"""
    permission_classes = [permissions.IsAuthenticated, IsProPlan]

    def get(self, request):
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response(
                {"error": "No hay restaurante asociado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        madrid_tz = ZoneInfo("Europe/Madrid")
        now_madrid = timezone.localtime(timezone.now(), madrid_tz)
        current_month = now_madrid.month
        current_year = now_madrid.year
        month_start = datetime.datetime(current_year, current_month, 1, 0, 0, 0, tzinfo=madrid_tz)
        next_year = current_year + 1 if current_month == 12 else current_year
        next_month = 1 if current_month == 12 else current_month + 1
        month_end = datetime.datetime(next_year, next_month, 1, 0, 0, 0, tzinfo=madrid_tz) - timedelta(
            microseconds=1
        )
        onboarding_status = getattr(restaurant, "historical_onboarding_status", "PENDING")
        role = normalize_actor_role(getattr(request.user, "role", None))

        # 1. Datos live del mes actual (LaborCost, TPV unificado, Invoice)
        pos_summary = UnifiedPOSQueryService.get_sales_summary(
            restaurant,
            start_dt=month_start,
            end_dt=month_end,
        )
        pos_net = pos_summary["net_total"]

        purchases_agg = (
            Invoice.objects.filter(
                restaurant=restaurant,
                date__month=current_month,
                date__year=current_year,
                status=Invoice.Status.PROCESSED,
            )
            .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
            .aggregate(total=Sum(Coalesce("subtotal_amount", "total_amount")))["total"]
        )
        total_purchases_dec = purchases_agg or Decimal("0.00")

        if role == "STAFF":
            total_revenue_dec = pos_net
            total_labor_dec = Decimal("0.00")
        else:
            labor_agg = LaborCost.objects.filter(
                restaurant=restaurant,
                period_start__month=current_month,
                period_start__year=current_year,
            ).aggregate(
                total_rev=Sum("total_revenue_period"),
                gross_sal=Sum("gross_salary"),
                sec_cost=Sum("social_security_cost"),
                oth_cost=Sum("other_costs"),
            )
            live_labor_rev = labor_agg["total_rev"] or Decimal("0.00")
            total_revenue_dec = pos_net if pos_net > Decimal("0.00") else live_labor_rev
            total_labor_dec = (
                (labor_agg["gross_sal"] or Decimal("0.00"))
                + (labor_agg["sec_cost"] or Decimal("0.00"))
                + (labor_agg["oth_cost"] or Decimal("0.00"))
            )

        has_live_data = (
            total_revenue_dec > Decimal("0.00")
            or total_labor_dec > Decimal("0.00")
            or total_purchases_dec > Decimal("0.00")
        )

        break_even_daily: float | None = 0.0

        confirmed_baselines: list[MonthlyFinancialBaseline] = []
        if role != "STAFF":
            confirmed_baselines = list(
                MonthlyFinancialBaseline.objects.filter(
                    restaurant=restaurant,
                    status=MonthlyFinancialBaseline.Status.CONFIRMED,
                    is_deleted=False,
                ).order_by("period_year", "period_month")
            )

        if has_live_data:
            data_source = "verified_live"
            data_origin = "VERIFIED"
            total_revenue = float(total_revenue_dec)
            total_labor_amount = float(total_labor_dec)
            total_purchases = float(total_purchases_dec)

            labor_cost_percentage = (
                round((total_labor_amount / total_revenue) * 100, 1) if total_revenue > 0 else 0.0
            )
            food_cost_percentage = (
                round((total_purchases / total_revenue) * 100, 1) if total_revenue > 0 else 0.0
            )
            prime_cost_percentage = round(labor_cost_percentage + food_cost_percentage, 1)
            if role != "STAFF":
                break_even_daily = MetricsService._compute_break_even_daily(
                    live_revenue=total_revenue_dec,
                    live_invoices_total=total_purchases_dec,
                    live_labor_total=total_labor_dec,
                    confirmed_baselines=confirmed_baselines,
                )
        elif role != "STAFF":
            if confirmed_baselines:
                data_source = "manual_baseline"
                data_origin = "SELF_DECLARED_BASELINE"
                summary = compute_3m_summary(confirmed_baselines)
                count_dec = Decimal(len(confirmed_baselines))
                avg_labor = sum((b.total_labor_cost for b in confirmed_baselines), Decimal("0.00")) / count_dec
                avg_cogs = sum((b.effective_cogs for b in confirmed_baselines), Decimal("0.00")) / count_dec

                total_revenue = summary["avg_monthly_sales"]
                total_labor_amount = round(float(avg_labor), 2)
                total_purchases = round(float(avg_cogs), 2)
                labor_cost_percentage = round(summary["labor_cost_ratio"], 1)
                food_cost_percentage = round(summary["food_cost_ratio"], 1)
                prime_cost_percentage = round(summary["prime_cost_ratio"], 1)
                break_even_daily = summary["break_even_daily"]
            else:
                data_source = "none"
                data_origin = "NONE"
                total_revenue = 0.0
                total_labor_amount = 0.0
                total_purchases = 0.0
                labor_cost_percentage = 0.0
                food_cost_percentage = 0.0
                prime_cost_percentage = 0.0
        else:
            data_source = "none"
            data_origin = "NONE"
            total_revenue = 0.0
            total_labor_amount = 0.0
            total_purchases = 0.0
            labor_cost_percentage = 0.0
            food_cost_percentage = 0.0
            prime_cost_percentage = 0.0

        # Últimas 3 alertas activas (filtradas por RBAC para STAFF)
        alerts = filter_alerts_for_role(
            Alert.objects.filter(
                restaurant=restaurant,
                is_dismissed=False,
            ),
            role,
        ).order_by("-created_at")[:3]

        alert_serializer = AlertSerializer(alerts, many=True)

        if role == "STAFF":
            return Response({
                "labor_cost": None,
                "food_cost": None,
                "prime_cost_percentage": None,
                "break_even_daily": None,
                "total_revenue": None,
                "total_labor_amount": None,
                "total_purchases": None,
                "data_source": data_source,
                "data_origin": data_origin,
                "historical_onboarding_status": onboarding_status,
                "recent_alerts": alert_serializer.data,
            })

        from ai_core.models import AIEngineConfig

        ai_cfg = AIEngineConfig.objects.filter(restaurant=restaurant).first()
        food_cost_target = MetricsService._resolve_food_cost_target(restaurant)
        labor_cost_target = (
            float(ai_cfg.labor_cost_target_max)
            if ai_cfg is not None and ai_cfg.labor_cost_target_max is not None
            else 30.0
        )
        food_warning_max = (
            float(ai_cfg.food_cost_target_max)
            if ai_cfg is not None and ai_cfg.food_cost_target_max is not None
            else 32.0
        )
        labor_warning_max = (
            float(ai_cfg.labor_cost_target_max)
            if ai_cfg is not None and ai_cfg.labor_cost_target_max is not None
            else 35.0
        )

        return Response({
            "labor_cost": {
                "percentage": labor_cost_percentage,
                "target": labor_cost_target,
                "status": "warning" if labor_cost_percentage > labor_warning_max else "optimal",
            },
            "food_cost": {
                "percentage": food_cost_percentage,
                "target": food_cost_target,
                "status": "warning" if food_cost_percentage > food_warning_max else "optimal",
            },
            "prime_cost_percentage": prime_cost_percentage,
            "break_even_daily": break_even_daily,
            "total_revenue": total_revenue,
            "total_labor_amount": total_labor_amount,
            "total_purchases": total_purchases,
            "data_source": data_source,
            "data_origin": data_origin,
            "historical_onboarding_status": onboarding_status,
            "recent_alerts": alert_serializer.data,
        })


# ---------------------------------------------------------------------------
# Alertas y Nudges
# ---------------------------------------------------------------------------

class AlertViewSet(viewsets.ReadOnlyModelViewSet):
    """Consulta y descarte de Alertas del restaurante autenticado (solo lectura acotada para STAFF)."""
    serializer_class = AlertSerializer
    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def get_queryset(self):
        try:
            user = cast(Any, self.request.user)
            restaurant = getattr(user, "get_restaurant", None)
            if not restaurant:
                return Alert.objects.none()
            qs = Alert.objects.filter(
                restaurant=restaurant,
                is_dismissed=False,
            )
            return filter_alerts_for_role(qs, getattr(user, "role", None)).order_by("-created_at")
        except (ObjectDoesNotExist, AttributeError):
            return Alert.objects.none()

    @action(detail=True, methods=["post"])
    def dismiss(self, request, pk=None):
        """POST /api/v1/dashboard/alerts/{id}/dismiss/"""
        alert = self.get_object()
        alert.is_dismissed = True
        alert.dismissed_at = timezone.now()
        alert.save(update_fields=["is_dismissed", "dismissed_at"])
        return Response({"status": "Alerta descartada correctamente."})


# ---------------------------------------------------------------------------
# Gamificación
# ---------------------------------------------------------------------------

class GamificationMetricsView(views.APIView):
    """GET /api/v1/dashboard/gamification/ — Rachas y logros."""
    permission_classes = [permissions.IsAuthenticated, IsProPlan]

    def get(self, request):
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response({
                "streak": {"current": 0, "history": []},
                "badges": [],
            })

        # Fechas de actividad (días con facturas procesadas)
        raw_dates = (
            Invoice.objects.filter(
                restaurant=restaurant,
                status__in=[Invoice.Status.PROCESSED],
            )
            .values_list("date", flat=True)
            .distinct()
            .order_by("-date")
        )
        activity_dates = [d for d in raw_dates if d is not None]
        history = [d.isoformat() for d in activity_dates]

        # Cálculo de racha
        current_streak = 0
        if activity_dates:
            today = timezone.localdate()
            yesterday = today - timedelta(days=1)
            last_date = activity_dates[0]
            if last_date in (today, yesterday):
                current_streak = 1
                for i in range(len(activity_dates) - 1):
                    if activity_dates[i] - activity_dates[i + 1] == timedelta(days=1):
                        current_streak += 1
                    else:
                        break

        role = normalize_actor_role(getattr(request.user, "role", None))
        total_invoices = Invoice.objects.filter(restaurant=restaurant).count()

        badges = [
            {
                "id": "1",
                "name": "Cazador de Gastos",
                "description": "Has empezado a registrar tus facturas.",
                "icon": "🎯",
                "unlocked": total_invoices > 0,
                "category": "savings",
            },
            {
                "id": "3",
                "name": "Maestro del Orden",
                "description": "Tienes más de 10 facturas digitalizadas.",
                "icon": "⚡",
                "unlocked": total_invoices >= 10,
                "category": "efficiency",
            },
        ]
        if role != "STAFF":
            fraud_alerts = Alert.objects.filter(
                restaurant=restaurant, type=Alert.AlertType.FRAUD_DETECTED
            ).count()
            badges.insert(
                1,
                {
                    "id": "2",
                    "name": "Ojo de Halcón",
                    "description": "Detectaste un posible fraude con IA.",
                    "icon": "💎",
                    "unlocked": fraud_alerts > 0,
                    "category": "consistency",
                },
            )

        return Response({
            "streak": {"current": current_streak, "history": history},
            "badges": badges,
        })


# ---------------------------------------------------------------------------
# Diagnóstico del Motor IA
#
# POR QUÉ EXISTE
# --------------
# El fallo P0 de la auditoría (el OCR llevaba caído desde que Google retiró
# `gemini-2.0-flash`) no se detectó porque **nada comprobaba la salud del motor**.
# El fallback devolvía datos inventados con status "success" y todo parecía
# funcionar. Este endpoint hace visible el estado real antes de procesar datos.
# ---------------------------------------------------------------------------

class AIEngineHealthView(views.APIView):
    """GET /api/v1/dashboard/ai-health/ — Estado del motor IA.

    Solo para administradores: expone config tensa del motor (nombres de modelo,
    presencia de credenciales) que no debe ser pública.
    """

    permission_classes = [permissions.IsAdminUser | IsAdminSimbionteRole]

    def get(self, request):
        from django.conf import settings as django_settings

        from .services.token_budget import MONTHLY_BUDGET_EUR, SAFE_INPUT_CEILING_TOKENS
        from .services.token_engine import PRICING
        from .static_rules import (
            StaticRulesNotFound,
            current_version,
            load_static_rules,
        )

        ai_settings = getattr(django_settings, "AI_ENGINE_SETTINGS", {})
        ocr_model = ai_settings.get("GEMINI_OCR_MODEL", "")
        reasoning_model = ai_settings.get("DEEPSEEK_MODEL", "")

        # El bloque estático es obligatorio: sin él no hay caché compartida ni
        # escudo Anti-HERMES. Si falta, el motor no debe procesar nada.
        try:
            rules_loaded = bool(load_static_rules().strip())
            rules_error = None
        except StaticRulesNotFound as exc:
            rules_loaded = False
            rules_error = str(exc)

        checks = {
            "google_credentials": bool(ai_settings.get("GOOGLE_API_KEY")),
            "deepseek_credentials": bool(ai_settings.get("DEEPSEEK_API_KEY")),
            "ocr_model_configured": bool(ocr_model),
            "reasoning_model_configured": bool(reasoning_model),
            "ocr_model_priced": ocr_model in PRICING,
            "reasoning_model_priced": reasoning_model in PRICING,
            "static_rules_loaded": rules_loaded,
            "simulation_disabled": not bool(getattr(django_settings, "AI_ALLOW_SIMULATION", False)),
        }

        degraded = not all(checks.values())

        return Response({
            "status": "degraded" if degraded else "ok",
            "checks": checks,
            "config": {
                "ocr_model": ocr_model,
                "reasoning_model": reasoning_model,
                "static_rules_version": current_version(),
                "input_ceiling_tokens": SAFE_INPUT_CEILING_TOKENS,
                "monthly_budget_eur": str(MONTHLY_BUDGET_EUR),
                "simulation_allowed": bool(getattr(django_settings, "AI_ALLOW_SIMULATION", False)),
            },
            "priced_models": sorted(PRICING.keys()),
            "warnings": [w for w in [
                rules_error,
                None if checks["ocr_model_priced"] else (
                    f"El modelo OCR '{ocr_model}' no tiene tarifa definida en PRICING."
                ),
                None if checks["reasoning_model_priced"] else (
                    f"El modelo de razonamiento '{reasoning_model}' no tiene tarifa definida en PRICING."
                ),
                None if checks["simulation_disabled"] else (
                    "AI_ALLOW_SIMULATION está activo. En producción esto permite que un "
                    "fallo de credenciales devuelva facturas de ejemplo."
                ),
            ] if w],
        })


class CFOChatView(views.APIView):
    """POST /api/v1/dashboard/chat/ — Asistente CFO IA Omnisciente (Zero-Hallucination)."""

    permission_classes = [permissions.IsAuthenticated, IsProPlan]
    throttle_classes = [CFOChatRateThrottle]

    def post(self, request):
        from django.conf import settings as django_settings

        if not bool(getattr(django_settings, "FEATURE_CFO_CHAT_ENABLED", False)):
            return Response(
                {
                    "error": "El Chat CFO IA se habilitará próximamente.",
                    "code": "feature_cfo_chat_disabled",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        serializer = CFOChatRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Zero Trust: tenant y rol resueltos exclusivamente desde el servidor.
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response(
                {"error": "No hay restaurante asociado a tu cuenta."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        actor_role = getattr(request.user, "role", "STAFF")
        validated = serializer.validated_data
        message = validated["message"]
        history_turns = [
            ChatMessage(
                role=MessageRole.USER if turn["role"] == "user" else MessageRole.ASSISTANT,
                content=turn["content"],
            )
            for turn in validated.get("history", [])
        ]

        agent = CFOLLMAgent()
        try:
            cfo_resp = agent.chat(
                user_message=message,
                context=restaurant.pk,
                conversation_history=history_turns,
                actor_role=actor_role,
                thinking=False,
                strict_abstention=True,
            )
        except TenantIsolationError as exc:
            return Response(
                {"error": "tenant_isolation_error", "detail": str(exc)},
                status=status.HTTP_403_FORBIDDEN,
            )
        except AIBudgetExceededError as exc:
            return Response(
                {
                    "error": "budget_cap_exceeded",
                    "code": "budget_cap_exceeded",
                    "detail": str(exc),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except SimulationNotAllowed as exc:
            return Response(
                {"error": "ai_unavailable", "detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except LLMProviderError:
            return Response(
                {
                    "error": "ai_provider_error",
                    "detail": "Error temporal comunicando con el proveedor de IA.",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(
            {
                "message": cfo_resp.message,
                "citations": cfo_resp.citations,
                "data_references": cfo_resp.data_references,
                "metadata": cfo_resp.metadata,
                "action_type": cfo_resp.action_type,
                "requires_action": cfo_resp.requires_action,
                "abstained": cfo_resp.abstained,
                "is_fiscal_auditable": cfo_resp.is_fiscal_auditable,
                "grounding_violation": cfo_resp.grounding_violation,
                "confidence": cfo_resp.confidence,
                "nudges": cfo_resp.nudges,
                "provider_used": cfo_resp.provider_used,
                "tokens_used": cfo_resp.tokens_used,
                "cached_tokens": cfo_resp.cached_tokens,
                "cost_eur": cfo_resp.cost_eur,
                "latency_ms": cfo_resp.latency_ms,
                "simulated": cfo_resp.simulated,
            },
            status=status.HTTP_200_OK,
        )

from __future__ import annotations

import re
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Q, Sum
from django.utils import timezone

from ai_core.models import AIEngineConfig
from finance.models import (
    Alert,
    BankTransaction,
    Invoice,
    LaborCost,
    ManualCashBalance,
    ManualZClose,
    MonthlyFinancialBaseline,
)
from finance.serializers import InvoiceSerializer
from finance.services.baseline_service import compute_3m_summary
from finance.services.fiscal_service import build_fiscal_projection, compute_fiscal_health_score
from pos_integrations.services import UnifiedPOSQueryService

_MADRID_TZ = ZoneInfo("Europe/Madrid")
_MONTHLY_EUR_RE = re.compile(r"([0-9]+(?:[.,][0-9]{1,2})?)\s*€\s*/\s*mes", re.IGNORECASE)
_WEEKLY_EUR_RE = re.compile(r"([0-9]+(?:[.,][0-9]{1,2})?)\s*€\s*/\s*sem(?:ana)?", re.IGNORECASE)
_GENERIC_EUR_RE = re.compile(r"([0-9]+(?:[.,][0-9]{1,2})?)\s*€")
_WEEKS_PER_MONTH = Decimal("4.33")


class MetricsService:
    @staticmethod
    def _compute_cash_balance(restaurant: Any, confirmed_baselines: list[MonthlyFinancialBaseline]) -> float:
        """
        Calcula el saldo de tesorería del restaurante a partir de `BankTransaction`.

        Convención contable de `BankTransaction.amount` (normalizada en `plaid_service`):
          - Abonos / ingresos: positivos (`> 0`).
          - Cargos / gastos: negativos (`< 0`).
        Por tanto, `Sum("amount")` arroja directamente el flujo neto de caja.
        """
        bank_tx_total = BankTransaction.objects.filter(
            connection__restaurant=restaurant,
            connection__is_active=True,
            is_removed=False,
        ).aggregate(total=Sum("amount"))["total"]

        if bank_tx_total is not None:
            quantized = Decimal(str(bank_tx_total)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return float(quantized)

        latest_manual_balance = (
            ManualCashBalance.objects.filter(restaurant=restaurant)
            .order_by("-recorded_at", "-id")
            .only("total_balance")
            .first()
        )
        if latest_manual_balance is not None:
            quantized = Decimal(str(latest_manual_balance.total_balance)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            return float(quantized)

        for baseline in reversed(confirmed_baselines):
            if baseline.closing_bank_balance is not None:
                quantized = Decimal(str(baseline.closing_bank_balance)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                return float(quantized)

        return 0.0

    @staticmethod
    def _compute_pos_sales_today(restaurant: Any, now: Any) -> float:
        madrid_today = timezone.localtime(now, _MADRID_TZ).date()
        pos_today_summary = UnifiedPOSQueryService.get_sales_summary(
            restaurant,
            target_date=madrid_today,
        )
        pos_net = Decimal(str(pos_today_summary["net_total"] or Decimal("0.00")))
        if pos_net > Decimal("0.00"):
            return float(pos_net)

        manual_today = (
            ManualZClose.objects.filter(
                restaurant=restaurant,
                close_date=madrid_today,
            ).aggregate(total=Sum("total_sales"))["total"]
            or Decimal("0.00")
        )
        return float(manual_today)

    @staticmethod
    def _compute_fiscal_health_score(
        restaurant: Any,
        *,
        total_balance: float | Decimal | None = None,
    ) -> int:
        return compute_fiscal_health_score(restaurant, total_balance=total_balance)

    @staticmethod
    def _resolve_food_cost_target(restaurant: Any) -> float:
        config = AIEngineConfig.objects.filter(restaurant=restaurant).first()
        if config is not None and config.food_cost_target_max is not None:
            return float(config.food_cost_target_max)
        return 30.0

    @staticmethod
    def _compute_aeat_weekly_reserve(restaurant: Any) -> float:
        fiscal_proj = build_fiscal_projection(restaurant)
        month_debt = Decimal(str(fiscal_proj["month"].get("total_deuda", 0.0)))
        if month_debt <= Decimal("0.00"):
            return 0.0
        return float((month_debt / _WEEKS_PER_MONTH).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    @staticmethod
    def _extract_alert_weekly_impact(alert: Alert) -> Decimal:
        text = f"{alert.title} {alert.description}"
        lower_text = text.lower()
        if (
            alert.type == Alert.AlertType.OPPORTUNITY
            and "vinculada con movimiento bancario" in lower_text
            and not alert.is_dismissed
        ):
            return Decimal("0.00")

        monthly_match = _MONTHLY_EUR_RE.search(text)
        if monthly_match:
            val = Decimal(monthly_match.group(1).replace(",", "."))
            return (val / _WEEKS_PER_MONTH).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        weekly_match = _WEEKLY_EUR_RE.search(text)
        if weekly_match:
            return Decimal(weekly_match.group(1).replace(",", ".")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        has_impact_keyword = any(
            kw in lower_text for kw in ("impacto", "ahorro", "fuga", "perdiendo", "ahorrar")
        )
        if alert.is_dismissed or alert.type == Alert.AlertType.OPPORTUNITY or has_impact_keyword:
            generic_match = _GENERIC_EUR_RE.search(text)
            if generic_match:
                val = Decimal(generic_match.group(1).replace(",", "."))
                return (val / _WEEKS_PER_MONTH).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        return Decimal("0.00")

    @staticmethod
    def _compute_weekly_savings(restaurant: Any, since_dt: Any) -> float:
        relevant_types = [
            Alert.AlertType.OPPORTUNITY,
            Alert.AlertType.PRICE_SPIKE,
            Alert.AlertType.MERMA_RISK,
            Alert.AlertType.PRIME_COST_HIGH,
        ]
        alerts = Alert.objects.filter(
            restaurant=restaurant,
            type__in=relevant_types,
        ).filter(
            Q(created_at__gte=since_dt) | Q(is_dismissed=True, dismissed_at__gte=since_dt)
        )
        total = sum((MetricsService._extract_alert_weekly_impact(a) for a in alerts), Decimal("0.00"))
        return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    @staticmethod
    def _compute_break_even_daily(
        live_revenue: Decimal,
        live_invoices_total: Decimal,
        live_labor_total: Decimal,
        confirmed_baselines: list[MonthlyFinancialBaseline],
    ) -> float:
        if live_revenue <= Decimal("0.00"):
            return 0.0
        gross_margin_ratio = (live_revenue - live_invoices_total) / live_revenue
        if gross_margin_ratio <= Decimal("0.00"):
            return 0.0

        latest_baseline = confirmed_baselines[-1] if confirmed_baselines else None
        labor_component = (
            live_labor_total
            if live_labor_total > Decimal("0.00")
            else (latest_baseline.total_labor_cost if latest_baseline is not None else Decimal("0.00"))
        )
        opex_component = latest_baseline.total_opex_cost if latest_baseline is not None else Decimal("0.00")
        structural_costs = labor_component + opex_component
        if structural_costs <= Decimal("0.00"):
            return 0.0

        break_even_monthly = structural_costs / gross_margin_ratio
        return float((break_even_monthly / Decimal("30")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    @staticmethod
    def _compute_live_trends(
        restaurant: Any,
        now: Any,
        last_30_days: Any,
        last_30_days_dt: Any,
        live_revenue: Decimal,
        food_cost_pct: float,
        gross_margin: float,
    ) -> tuple[float, float]:
        if live_revenue <= Decimal("0.00"):
            return 0.0, 0.0

        prev_60_days_dt = now - timedelta(days=60)
        prev_end_dt = last_30_days_dt - timedelta(microseconds=1)
        prev_60_days = last_30_days - timedelta(days=30)

        prev_pos_summary = UnifiedPOSQueryService.get_sales_summary(
            restaurant,
            start_dt=prev_60_days_dt,
            end_dt=prev_end_dt,
        )
        prev_pos_rev = prev_pos_summary["net_total"]
        if prev_pos_rev > Decimal("0.00"):
            prev_revenue = prev_pos_rev
        else:
            prev_labor_rev = (
                LaborCost.objects.filter(
                    restaurant=restaurant,
                    period_start__gte=prev_60_days,
                    period_start__lt=last_30_days,
                ).aggregate(total_rev=Sum("total_revenue_period"))["total_rev"]
                or Decimal("0.00")
            )
            prev_revenue = prev_labor_rev

        if prev_revenue <= Decimal("0.00"):
            return 0.0, 0.0

        prev_invoices_total = (
            Invoice.objects.filter(
                restaurant=restaurant,
                status=Invoice.Status.PROCESSED,
                date__gte=prev_60_days,
                date__lt=last_30_days,
            )
            .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
            .aggregate(total=Sum("total_amount"))["total"]
            or Decimal("0.00")
        )
        prev_food_cost = float((prev_invoices_total / prev_revenue) * Decimal("100"))
        prev_gross_margin = float(((prev_revenue - prev_invoices_total) / prev_revenue) * Decimal("100"))
        return round(gross_margin - prev_gross_margin, 1), round(food_cost_pct - prev_food_cost, 1)

    @staticmethod
    def get_dashboard_metrics(restaurant: Any) -> dict[str, Any]:
        now = timezone.now()
        last_30_days_dt = now - timedelta(days=30)
        last_30_days = timezone.localtime(now, _MADRID_TZ).date() - timedelta(days=30)

        # 1. Datos live verificados (últimos 30 días, excluyendo CIF ajeno MISMATCH)
        live_invoices_total = (
            Invoice.objects.filter(
                restaurant=restaurant,
                status=Invoice.Status.PROCESSED,
                date__gte=last_30_days,
            )
            .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
            .aggregate(total=Sum("total_amount"))["total"]
            or Decimal("0.00")
        )

        # Ventas TPV unificadas (POSSaleRecord + POSReceipt sin doble conteo)
        pos_summary = UnifiedPOSQueryService.get_sales_summary(
            restaurant,
            start_dt=last_30_days_dt,
        )
        pos_net_revenue = pos_summary["net_total"]

        labor_agg = LaborCost.objects.filter(
            restaurant=restaurant,
            period_start__gte=last_30_days,
        ).aggregate(
            total_rev=Sum("total_revenue_period"),
            gross_sal=Sum("gross_salary"),
            sec_cost=Sum("social_security_cost"),
            oth_cost=Sum("other_costs"),
        )
        labor_revenue = labor_agg["total_rev"] or Decimal("0.00")
        live_labor_total = (
            (labor_agg["gross_sal"] or Decimal("0.00"))
            + (labor_agg["sec_cost"] or Decimal("0.00"))
            + (labor_agg["oth_cost"] or Decimal("0.00"))
        )

        manual_z_30d = (
            ManualZClose.objects.filter(
                restaurant=restaurant,
                close_date__gte=last_30_days,
            ).aggregate(total=Sum("total_sales"))["total"]
            or Decimal("0.00")
        )
        live_revenue = (
            pos_net_revenue
            if pos_net_revenue > Decimal("0.00")
            else (manual_z_30d if manual_z_30d > Decimal("0.00") else labor_revenue)
        )
        has_live_data = (
            live_revenue > Decimal("0.00")
            or live_invoices_total > Decimal("0.00")
            or live_labor_total > Decimal("0.00")
        )

        recent_invoices = Invoice.objects.filter(restaurant=restaurant).order_by("-created_at")[:5]
        onboarding_status = getattr(restaurant, "historical_onboarding_status", "PENDING")

        confirmed_baselines = list(
            MonthlyFinancialBaseline.objects.filter(
                restaurant=restaurant,
                status=MonthlyFinancialBaseline.Status.CONFIRMED,
                is_deleted=False,
            ).order_by("period_year", "period_month")
        )

        cash_balance = MetricsService._compute_cash_balance(restaurant, confirmed_baselines)
        pos_sales_today = MetricsService._compute_pos_sales_today(restaurant, now)
        food_cost_target = MetricsService._resolve_food_cost_target(restaurant)

        if has_live_data:
            if live_revenue > Decimal("0.00"):
                food_cost_pct = round(float((live_invoices_total / live_revenue) * Decimal("100")), 1)
                labor_cost_pct = round(float((live_labor_total / live_revenue) * Decimal("100")), 1)
                prime_cost_pct = round(
                    float(((live_invoices_total + live_labor_total) / live_revenue) * Decimal("100")),
                    1,
                )
                gross_margin = round(
                    float(((live_revenue - live_invoices_total) / live_revenue) * Decimal("100")),
                    1,
                )
            else:
                food_cost_pct = 0.0
                labor_cost_pct = 0.0
                prime_cost_pct = 0.0
                gross_margin = 0.0

            gross_margin_trend, food_cost_trend = MetricsService._compute_live_trends(
                restaurant=restaurant,
                now=now,
                last_30_days=last_30_days,
                last_30_days_dt=last_30_days_dt,
                live_revenue=live_revenue,
                food_cost_pct=food_cost_pct,
                gross_margin=gross_margin,
            )
            aeat_weekly_reserve = MetricsService._compute_aeat_weekly_reserve(restaurant)
            weekly_savings = MetricsService._compute_weekly_savings(restaurant, last_30_days_dt)
            break_even_daily = MetricsService._compute_break_even_daily(
                live_revenue=live_revenue,
                live_invoices_total=live_invoices_total,
                live_labor_total=live_labor_total,
                confirmed_baselines=confirmed_baselines,
            )

            return {
                "gross_margin": gross_margin,
                "gross_margin_trend": gross_margin_trend,
                "food_cost": food_cost_pct,
                "food_cost_target": food_cost_target,
                "food_cost_trend": food_cost_trend,
                "labor_cost": labor_cost_pct,
                "prime_cost": prime_cost_pct,
                "avg_monthly_sales": round(float(live_revenue), 2),
                "break_even_daily": break_even_daily,
                "aeat_weekly_reserve": aeat_weekly_reserve,
                "weekly_savings": weekly_savings,
                "cash_balance": cash_balance,
                "pos_sales_today": pos_sales_today,
                "fiscal_health_score": MetricsService._compute_fiscal_health_score(
                    restaurant,
                    total_balance=cash_balance,
                ),
                "data_source": "verified_live",
                "data_origin": "VERIFIED",
                "historical_onboarding_status": onboarding_status,
                "recent_activity": InvoiceSerializer(recent_invoices, many=True).data,
            }

        # 2. Fallback sin doble conteo: Baseline histórico confirmado (3M)
        if confirmed_baselines:
            summary = compute_3m_summary(confirmed_baselines)
            weekly_leak = (
                round(summary["monthly_leak_vs_60_pct"] / 4.33, 2)
                if summary["monthly_leak_vs_60_pct"] > 0
                else 0.0
            )
            return {
                "gross_margin": round(summary["gross_margin_pct"], 1),
                "gross_margin_trend": 0.0,
                "food_cost": round(summary["food_cost_ratio"], 1),
                "food_cost_target": food_cost_target,
                "food_cost_trend": 0.0,
                "labor_cost": round(summary["labor_cost_ratio"], 1),
                "prime_cost": round(summary["prime_cost_ratio"], 1),
                "avg_monthly_sales": summary["avg_monthly_sales"],
                "break_even_daily": summary["break_even_daily"],
                "aeat_weekly_reserve": summary["aeat_weekly_reserve"],
                "weekly_savings": weekly_leak,
                "cash_balance": cash_balance,
                "pos_sales_today": pos_sales_today,
                "fiscal_health_score": MetricsService._compute_fiscal_health_score(
                    restaurant,
                    total_balance=cash_balance,
                ),
                "data_source": "manual_baseline",
                "data_origin": "SELF_DECLARED_BASELINE",
                "historical_onboarding_status": onboarding_status,
                "recent_activity": [],
            }

        # 3. Sin datos aún -> 0.0 explícito (cero placeholders inventados)
        return {
            "gross_margin": 0.0,
            "gross_margin_trend": 0.0,
            "food_cost": 0.0,
            "food_cost_target": food_cost_target,
            "food_cost_trend": 0.0,
            "labor_cost": 0.0,
            "prime_cost": 0.0,
            "avg_monthly_sales": 0.0,
            "break_even_daily": 0.0,
            "aeat_weekly_reserve": 0.0,
            "weekly_savings": 0.0,
            "cash_balance": cash_balance,
            "pos_sales_today": pos_sales_today,
            "fiscal_health_score": None,
            "data_source": "none",
            "data_origin": "NONE",
            "historical_onboarding_status": onboarding_status,
            "recent_activity": [],
        }


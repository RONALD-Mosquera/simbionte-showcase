"""
ai_core/services/cfo_tools.py
-----------------------------
Registro de 8 Herramientas Deterministas Read-Only Scoped (``CFOToolRegistry``).

Garantías arquitectónicas:
  1. Aislamiento multi-tenant estricto (``_assert_isolation`` + ``TenantIsolationError``).
  2. Control RBAC por ``actor_role`` (``OWNER`` / ``ADMIN_SIMBIONTE`` vs ``STAFF``).
     - ``STAFF`` bloqueado en ``BankTransaction``/``BankConnection``, ``LaborCost``,
       y ``FiscalConfig``/``build_fiscal_projection``.
  3. Proyección segura sin secretos (``.defer()`` / ``.only()`` excluyendo tokens
     Fernet de ``BankConnection``, ``POSConnection``, ``PosterIntegration`` y
     nunca leyendo ``ocr_raw_text`` ni ``raw_payload`` para el prompt).
  4. Cero mezcla contable Anti-HERMES (``MonthlyFinancialBaseline`` jamás se suma
     con ``Invoice(status='PROCESSED')`` ni ``POSSaleRecord``).
  5. Toda aritmética financiera en Python usa ``decimal.Decimal`` (``ROUND_HALF_UP``).
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone

from .rag_service import TenantIsolationError, extract_supplier_hint

logger = logging.getLogger("ai_core.tools")

_MADRID_TZ = ZoneInfo("Europe/Madrid")
_ZERO = Decimal("0.00")
_CENT = Decimal("0.01")
_HUNDRED = Decimal("100.00")

ALLOWED_PRIVILEGED_ROLES = frozenset({"OWNER", "ADMIN_SIMBIONTE"})
SENSITIVE_ALERT_TYPES = (
    "LABOR_COST_HIGH",
    "LABOR_COST_LOW",
    "AEAT_TAX_RESERVE",
    "BANK_SYNC_ERROR",
    "PRIME_COST_HIGH",
    "FRAUD_DETECTED",
)
RESTRICTED_STAFF_RESPONSE: dict[str, Any] = {
    "restricted": True,
    "reason": "STAFF_RBAC_RESTRICTED",
}


def _dec(value: Any, default: Decimal = _ZERO) -> Decimal:
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return value if value.is_finite() else default
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() else default
    except (InvalidOperation, TypeError, ValueError):
        return default


def _q2(value: Any) -> Decimal:
    return _dec(value).quantize(_CENT, rounding=ROUND_HALF_UP)


def _q4(value: Any) -> Decimal:
    return _dec(value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def normalize_actor_role(actor_role: str | None) -> str:
    """Normaliza el rol del actor aplicando fail-closed hacia ``STAFF``."""
    normalized = (actor_role or "STAFF").strip().upper()
    if normalized in ALLOWED_PRIVILEGED_ROLES:
        return normalized
    return "STAFF"


def filter_alerts_for_role(queryset: Any, actor_role: str | None) -> Any:
    """Filtra alertas salariales, fiscales, bancarias y de fraude para usuarios STAFF."""
    if normalize_actor_role(actor_role) == "STAFF":
        return queryset.filter(labor_cost__isnull=True).exclude(type__in=SENSITIVE_ALERT_TYPES)
    return queryset


class CFOToolRegistry:
    """Catálogo determinista de 8 herramientas de solo lectura acotadas al tenant."""

    # ------------------------------------------------------------------
    # Guardias de Aislamiento
    # ------------------------------------------------------------------

    @staticmethod
    def _assert_restaurant(restaurant: Any) -> int:
        if restaurant is None or not getattr(restaurant, "pk", None):
            raise TenantIsolationError(
                "Se requiere una instancia persistida de Restaurant para ejecutar herramientas CFO."
            )
        return int(restaurant.pk)

    @classmethod
    def _assert_isolation(cls, restaurant: Any, **collections: Any) -> None:
        """Verifica en profundidad que cada fila recuperada pertenece al tenant."""
        restaurant_id = cls._assert_restaurant(restaurant)
        owner_id = getattr(restaurant, "owner_id", None)

        direct_tenant_keys = (
            "invoices",
            "staff_shifts",
            "labor_costs",
            "alerts",
            "bank_connections",
            "inventory_items",
            "recipes",
            "waste_logs",
            "baselines",
            "snapshots",
            "usages",
        )
        for key in direct_tenant_keys:
            for obj in collections.get(key) or []:
                if getattr(obj, "restaurant_id", None) != restaurant_id:
                    raise TenantIsolationError(
                        f"Fuga de tenant detectada en {key} ({getattr(obj, 'pk', '?')}): "
                        f"pertenece a restaurant_id={getattr(obj, 'restaurant_id', None)}, "
                        f"se solicitó {restaurant_id}."
                    )

        for cfg in collections.get("fiscal_configs") or []:
            if getattr(cfg, "restaurant_id", None) != restaurant_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en FiscalConfig ({getattr(cfg, 'pk', '?')})."
                )

        for tx in collections.get("bank_transactions") or []:
            conn = getattr(tx, "connection", None)
            if conn is None or getattr(conn, "restaurant_id", None) != restaurant_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en BankTransaction ({getattr(tx, 'pk', '?')})."
                )

        for sale in collections.get("pos_sales") or []:
            conn = getattr(sale, "connection", None)
            if conn is None or owner_id is None or getattr(conn, "user_id", None) != owner_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en POSSaleRecord ({getattr(sale, 'pk', '?')})."
                )

        for conn in collections.get("pos_connections") or []:
            if owner_id is None or getattr(conn, "user_id", None) != owner_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en POSConnection ({getattr(conn, 'pk', '?')})."
                )

        for receipt in collections.get("pos_receipts") or []:
            if getattr(receipt, "tenant_id", None) != restaurant_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en POSReceipt ({getattr(receipt, 'pk', '?')})."
                )

        for poster in collections.get("poster_integrations") or []:
            if getattr(poster, "tenant_id", None) != restaurant_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en PosterIntegration ({getattr(poster, 'pk', '?')})."
                )

    # ------------------------------------------------------------------
    # Herramienta 1: KPIs y Resumen de Caja
    # ------------------------------------------------------------------

    @classmethod
    def get_kpi_and_cash_summary(
        cls,
        restaurant: Any,
        actor_role: str = "OWNER",
    ) -> dict[str, Any]:
        """Ejecuta ``MetricsService.get_dashboard_metrics`` y último ``DashboardSnapshot``."""
        from ai_core.models import DashboardSnapshot
        from ai_core.services.metrics_service import MetricsService
        from finance.models import Invoice, MonthlyFinancialBaseline
        from pos_integrations.services import UnifiedPOSQueryService

        from .context_orchestrator import DataAvailabilityManifest

        cls._assert_restaurant(restaurant)
        role = normalize_actor_role(actor_role)
        manifest = DataAvailabilityManifest.for_restaurant(restaurant, actor_role=role)

        latest_snap = (
            DashboardSnapshot.objects.filter(restaurant=restaurant)
            .order_by("-period_year", "-period_month")
            .first()
        )
        if latest_snap is not None:
            cls._assert_isolation(restaurant, snapshots=[latest_snap])

        if role == "STAFF":
            # STAFF nunca dispara consultas ni recibe datos de BankTransaction o LaborCost.
            now = timezone.now()
            today_madrid = timezone.localtime(now, _MADRID_TZ).date()
            pos_today = UnifiedPOSQueryService.get_sales_summary(
                restaurant, target_date=today_madrid
            )
            pos_30d = UnifiedPOSQueryService.get_sales_summary(
                restaurant, start_dt=now - timedelta(days=30)
            )
            inv_count = (
                Invoice.objects.filter(
                    restaurant=restaurant, status=Invoice.Status.PROCESSED
                )
                .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
                .count()
            )
            has_live = pos_30d["net_total"] > _ZERO or inv_count > 0
            data_origin = "VERIFIED" if has_live else "NONE"
            metrics: dict[str, Any] = {
                "pos_sales_today": float(_q2(pos_today["net_total"])),
                "avg_monthly_sales": None,
                "fiscal_health_score": None,
                "data_source": "verified_live" if has_live else "none",
                "data_origin": data_origin,
                "cash_balance": None,
                "labor_cost": None,
                "prime_cost": None,
                "aeat_weekly_reserve": None,
                "restricted_fields": [
                    "avg_monthly_sales",
                    "cash_balance",
                    "labor_cost",
                    "prime_cost",
                    "aeat_weekly_reserve",
                    "fiscal_health_score",
                ],
            }
            snapshot_payload = None
        else:
            raw_metrics = MetricsService.get_dashboard_metrics(restaurant)
            metrics = {k: v for k, v in raw_metrics.items() if k != "recent_activity"}
            snapshot_payload = (
                {
                    "period": f"{latest_snap.period_year}-{latest_snap.period_month:02d}",
                    "total_revenue": str(_q2(latest_snap.total_revenue))
                    if latest_snap.total_revenue is not None
                    else None,
                    "total_cost_of_goods": str(_q2(latest_snap.total_cost_of_goods))
                    if latest_snap.total_cost_of_goods is not None
                    else None,
                    "total_labor_cost": str(_q2(latest_snap.total_labor_cost))
                    if latest_snap.total_labor_cost is not None
                    else None,
                    "food_cost_ratio": latest_snap.food_cost_ratio,
                    "labor_cost_ratio": latest_snap.labor_cost_ratio,
                    "gross_margin": str(_q2(latest_snap.gross_margin))
                    if latest_snap.gross_margin is not None
                    else None,
                    "invoice_count": latest_snap.invoice_count,
                    "active_alerts_count": latest_snap.active_alerts_count,
                    "is_stale": latest_snap.is_stale,
                }
                if latest_snap is not None
                else None
            )

        data_origin = str(metrics.get("data_origin", "NONE"))
        has_verified_data = data_origin == "VERIFIED"
        if not has_verified_data and role != "STAFF":
            # También es auditable si hay bancos conectados con transacciones reales.
            has_verified_data = manifest.bank_tx_count > 0 or manifest.invoices_count > 0 or manifest.pos_sales_count > 0
            if data_origin == "SELF_DECLARED_BASELINE" and manifest.invoices_count == 0 and manifest.pos_sales_count == 0:
                has_verified_data = False

        # Nunca mezclar baseline con live si hay live; reflejar bandera explícita.
        has_baseline_only = (
            data_origin == "SELF_DECLARED_BASELINE"
            and MonthlyFinancialBaseline.objects.filter(
                restaurant=restaurant,
                status=MonthlyFinancialBaseline.Status.CONFIRMED,
                is_deleted=False,
            ).exists()
        )
        is_fiscal_auditable = has_verified_data and not has_baseline_only

        return {
            "tool": "get_kpi_and_cash_summary",
            "metrics": metrics,
            "latest_snapshot": snapshot_payload,
            "availability": manifest.as_dict(),
            "is_fiscal_auditable": is_fiscal_auditable,
            "data_trust_tier": "SELF_DECLARED_BASELINE" if has_baseline_only else data_origin,
            "allowed_refs": set(),
        }

    # ------------------------------------------------------------------
    # Herramienta 2: Facturas y Proveedores (OCR / Verificadas)
    # ------------------------------------------------------------------

    @classmethod
    def query_invoices_and_suppliers(
        cls,
        restaurant: Any,
        query: str = "",
        days: int = 90,
        actor_role: str = "OWNER",
    ) -> dict[str, Any]:
        """Consulta ``Invoice(status='PROCESSED')`` + ``InvoiceLineItem`` con totales en ``Decimal``."""
        from finance.models import Invoice

        cls._assert_restaurant(restaurant)
        cutoff = timezone.localdate() - timedelta(days=max(1, days))

        base_qs = (
            Invoice.objects.filter(
                restaurant=restaurant,
                status=Invoice.Status.PROCESSED,
            )
            .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
            .filter(Q(date__gte=cutoff) | Q(date__isnull=True))
            .defer("ocr_raw_text")
            .prefetch_related("line_items")
            .order_by("-date", "-id")
        )
        all_invoices = list(base_qs)
        cls._assert_isolation(restaurant, invoices=all_invoices)

        supplier_hint = extract_supplier_hint(query)
        filtered_invoices = all_invoices
        if supplier_hint:
            matched = [
                inv
                for inv in all_invoices
                if supplier_hint.lower() in (inv.supplier or "").lower()
            ]
            if matched:
                filtered_invoices = matched

        total_spend = _ZERO
        total_subtotal = _ZERO
        total_tax = _ZERO
        by_supplier_map: dict[str, dict[str, Any]] = {}
        line_history: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        allowed_refs: set[tuple[str, str]] = set()
        invoice_rows: list[dict[str, Any]] = []

        for inv in filtered_invoices:
            uuid_full = str(inv.id)
            uuid8 = uuid_full[:8]
            ref_tag = f"Invoice#{uuid8}"
            allowed_refs.add(("Invoice", uuid8))
            allowed_refs.add(("Invoice", uuid_full))

            subtotal = _q2(inv.subtotal_amount)
            tax = _q2(inv.tax_amount)
            total = _q2(inv.total_amount)
            total_subtotal += subtotal
            total_tax += tax
            total_spend += total

            sup_name = (inv.supplier or "Proveedor desconocido").strip()
            sup_bucket = by_supplier_map.setdefault(
                sup_name,
                {
                    "supplier": sup_name,
                    "supplier_tax_id": inv.supplier_tax_id or "",
                    "invoice_count": 0,
                    "subtotal_amount": _ZERO,
                    "tax_amount": _ZERO,
                    "total_amount": _ZERO,
                },
            )
            sup_bucket["invoice_count"] += 1
            sup_bucket["subtotal_amount"] += subtotal
            sup_bucket["tax_amount"] += tax
            sup_bucket["total_amount"] += total

            items_payload: list[dict[str, Any]] = []
            inv_date = inv.date or inv.created_at.date()
            for item in inv.line_items.all():
                unit_norm = (item.unit or "ud").strip() or "ud"
                u_price = _q4(item.unit_price)
                qty = _dec(item.quantity)
                t_price = _q2(item.total_price)
                items_payload.append(
                    {
                        "product_name": item.product_name,
                        "quantity": str(qty),
                        "unit": unit_norm,
                        "unit_price": str(u_price),
                        "total_price": str(t_price),
                    }
                )
                key = (sup_name.lower(), item.product_name.strip().lower(), unit_norm.lower())
                line_history.setdefault(key, []).append(
                    {
                        "product_name": item.product_name.strip(),
                        "unit": unit_norm,
                        "unit_price": u_price,
                        "date": inv_date,
                        "invoice_ref": ref_tag,
                        "supplier": sup_name,
                    }
                )

            invoice_rows.append(
                {
                    "id": uuid_full,
                    "uuid8": uuid8,
                    "ref": ref_tag,
                    "supplier": sup_name,
                    "supplier_tax_id": inv.supplier_tax_id or "",
                    "invoice_number": inv.invoice_number or "s/n",
                    "date": inv.date.isoformat() if inv.date else "sin fecha",
                    "subtotal_amount": str(subtotal),
                    "tax_amount": str(tax),
                    "total_amount": str(total),
                    "line_items": items_payload[:10],
                }
            )

        by_supplier = sorted(
            [
                {
                    "supplier": v["supplier"],
                    "supplier_tax_id": v["supplier_tax_id"],
                    "invoice_count": v["invoice_count"],
                    "subtotal_amount": str(_q2(v["subtotal_amount"])),
                    "tax_amount": str(_q2(v["tax_amount"])),
                    "total_amount": str(_q2(v["total_amount"])),
                }
                for v in by_supplier_map.values()
            ],
            key=lambda x: Decimal(x["total_amount"]),
            reverse=True,
        )

        price_variations: list[dict[str, Any]] = []
        for (_sup_key, _prod_key, _unit_key), entries in line_history.items():
            if len(entries) < 2:
                continue
            entries.sort(key=lambda e: (e["date"], e["invoice_ref"]))
            first = entries[0]
            last = entries[-1]
            if first["unit_price"] > Decimal("0") and last["unit_price"] != first["unit_price"]:
                delta = _q4(last["unit_price"] - first["unit_price"])
                pct = _q2((delta / first["unit_price"]) * _HUNDRED)
                price_variations.append(
                    {
                        "product_name": last["product_name"],
                        "unit": last["unit"],
                        "supplier": last["supplier"],
                        "first_price": str(first["unit_price"]),
                        "last_price": str(last["unit_price"]),
                        "delta_eur": str(delta),
                        "delta_pct": str(pct),
                        "first_ref": first["invoice_ref"],
                        "last_ref": last["invoice_ref"],
                    }
                )
        price_variations.sort(key=lambda v: abs(Decimal(v["delta_pct"])), reverse=True)

        return {
            "tool": "query_invoices_and_suppliers",
            "days": days,
            "supplier_filter": supplier_hint or None,
            "invoice_count": len(filtered_invoices),
            "total_subtotal": str(_q2(total_subtotal)),
            "total_tax": str(_q2(total_tax)),
            "total_spend": str(_q2(total_spend)),
            "by_supplier": by_supplier[:15],
            "price_variations": price_variations[:15],
            "invoices": invoice_rows[:20],
            "is_fiscal_auditable": len(filtered_invoices) > 0,
            "data_trust_tier": "VERIFIED",
            "allowed_refs": allowed_refs,
        }

    # ------------------------------------------------------------------
    # Herramienta 3: Ventas TPV y Productos (Unificado sin doble conteo)
    # ------------------------------------------------------------------

    @classmethod
    def query_pos_sales_and_products(
        cls,
        restaurant: Any,
        days: int = 30,
        actor_role: str = "OWNER",
    ) -> dict[str, Any]:
        """Usa ``UnifiedPOSQueryService`` (``POSSaleRecord`` + ``POSReceipt``)."""
        from pos_integrations.models import POSConnection, PosterIntegration
        from pos_integrations.services import PosterClient, UnifiedPOSQueryService

        cls._assert_restaurant(restaurant)
        cutoff_dt = timezone.now() - timedelta(days=max(1, days))

        # Proyección segura sin secretos en conexiones POS / Poster.
        if getattr(restaurant, "owner_id", None):
            pos_conns = list(
                POSConnection.objects.filter(user_id=restaurant.owner_id).defer(
                    "_api_key", "_access_token", "_refresh_token"
                )
            )
            cls._assert_isolation(restaurant, pos_connections=pos_conns)
        poster_integrations = list(
            PosterIntegration.objects.filter(tenant=restaurant).defer(
                "_access_token", "_webhook_secret"
            )
        )
        cls._assert_isolation(restaurant, poster_integrations=poster_integrations)

        summary = UnifiedPOSQueryService.get_sales_summary(restaurant, start_dt=cutoff_dt)
        sale_records_qs, unreconciled_receipts_qs = UnifiedPOSQueryService._get_scoped_querysets(
            restaurant, start_dt=cutoff_dt
        )

        sale_records = list(
            sale_records_qs.select_related("connection")
            .defer(
                "connection___api_key",
                "connection___access_token",
                "connection___refresh_token",
                "raw_payload",
            )
            .order_by("-fecha")[:5000]
        )
        unreconciled_receipts = list(unreconciled_receipts_qs.order_by("-closed_at")[:5000])
        cls._assert_isolation(
            restaurant,
            pos_sales=sale_records,
            pos_receipts=unreconciled_receipts,
        )

        tickets: list[dict[str, Any]] = []
        for rec in sale_records:
            net_val = max(_ZERO, _q2(rec.total) - _q2(rec.total_tax))
            tickets.append(
                {
                    "id": rec.pk,
                    "source_model": "POSSaleRecord",
                    "provider": rec.connection.provider_name,
                    "ticket_number": rec.ticket_number,
                    "timestamp": rec.fecha,
                    "total": _q2(rec.total),
                    "total_tax": _q2(rec.total_tax),
                    "net_total": net_val,
                    "line_items": rec.line_items or [],
                }
            )

        dummy_poster = PosterClient(connection=None)
        for receipt in unreconciled_receipts:
            extracted = UnifiedPOSQueryService._extract_receipt_normalized_data(receipt, dummy_poster)
            net_val = max(_ZERO, _q2(extracted["total"]) - _q2(extracted["total_tax"]))
            tickets.append(
                {
                    "id": receipt.pk,
                    "source_model": "POSReceipt",
                    "provider": "POSTER",
                    "ticket_number": extracted["ticket_number"],
                    "timestamp": receipt.closed_at,
                    "total": _q2(extracted["total"]),
                    "total_tax": _q2(extracted["total_tax"]),
                    "net_total": net_val,
                    "line_items": extracted["line_items"],
                }
            )

        tickets.sort(key=lambda t: t["timestamp"], reverse=True)

        hourly_buckets: dict[str, dict[str, Any]] = {}
        product_buckets: dict[str, dict[str, Any]] = {}
        allowed_refs: set[tuple[str, str]] = set()
        recent_tickets: list[dict[str, Any]] = []

        for idx, t in enumerate(tickets):
            tid = str(t["id"])
            raw_tnum = str(t["ticket_number"] or "").strip()
            tnum = re.sub(r"\s+", "_", raw_tnum) if raw_tnum else ""
            allowed_refs.add(("Ticket", tid))
            if tnum:
                allowed_refs.add(("Ticket", tnum))

            ts = t["timestamp"]
            local_ts = (
                timezone.localtime(ts, _MADRID_TZ)
                if timezone.is_aware(ts)
                else ts.replace(tzinfo=_MADRID_TZ)
            )
            hour_key = f"{local_ts.hour:02d}:00"
            h_bucket = hourly_buckets.setdefault(
                hour_key, {"hour": hour_key, "tickets": 0, "gross_total": _ZERO, "net_total": _ZERO}
            )
            h_bucket["tickets"] += 1
            h_bucket["gross_total"] += t["total"]
            h_bucket["net_total"] += t["net_total"]

            for item in t["line_items"] if isinstance(t["line_items"], list) else []:
                if not isinstance(item, dict):
                    continue
                prod_name = str(
                    item.get("nombre") or item.get("name") or item.get("product_name") or ""
                ).strip()
                if not prod_name:
                    continue
                qty = _dec(item.get("cantidad") if "cantidad" in item else item.get("quantity"), Decimal("1"))
                unit_p = _dec(
                    item.get("precio_unitario") if "precio_unitario" in item else item.get("unit_price"),
                    _ZERO,
                )
                line_rev = (qty * unit_p).quantize(_CENT, rounding=ROUND_HALF_UP)
                p_key = prod_name.lower()
                p_bucket = product_buckets.setdefault(
                    p_key, {"product_name": prod_name, "quantity": Decimal("0"), "revenue": _ZERO}
                )
                p_bucket["quantity"] += qty
                p_bucket["revenue"] += line_rev

            if idx < 15:
                recent_tickets.append(
                    {
                        "id": t["id"],
                        "ref": f"Ticket#{tid}",
                        "ticket_number": tnum,
                        "provider": t["provider"],
                        "timestamp": local_ts.strftime("%Y-%m-%d %H:%M"),
                        "total": str(t["total"]),
                        "net_total": str(t["net_total"]),
                        "total_tax": str(t["total_tax"]),
                    }
                )

        ticket_count = int(summary["ticket_count"])
        sr_count = int(summary.get("sale_records_count") or 0)
        ur_count = int(summary.get("unreconciled_receipts_count") or 0)
        truncated = sr_count > 5000 or ur_count > 5000
        gross_total = _q2(summary["gross_total"])
        net_total = _q2(summary["net_total"])
        tax_total = _q2(summary["tax_total"])

        avg_ticket_gross = (
            (gross_total / Decimal(ticket_count)).quantize(_CENT, rounding=ROUND_HALF_UP)
            if ticket_count > 0
            else _ZERO
        )
        avg_ticket_net = (
            (net_total / Decimal(ticket_count)).quantize(_CENT, rounding=ROUND_HALF_UP)
            if ticket_count > 0
            else _ZERO
        )

        hourly_breakdown = sorted(
            [
                {
                    "hour": v["hour"],
                    "tickets": v["tickets"],
                    "gross_total": str(_q2(v["gross_total"])),
                    "net_total": str(_q2(v["net_total"])),
                }
                for v in hourly_buckets.values()
            ],
            key=lambda x: x["hour"],
        )

        top_products = sorted(
            [
                {
                    "product_name": v["product_name"],
                    "quantity": str(_q2(v["quantity"])),
                    "revenue": str(_q2(v["revenue"])),
                }
                for v in product_buckets.values()
            ],
            key=lambda x: (Decimal(x["quantity"]), Decimal(x["revenue"])),
            reverse=True,
        )[:15]

        return {
            "tool": "query_pos_sales_and_products",
            "days": days,
            "ticket_count": ticket_count,
            "gross_total": str(gross_total),
            "net_total": str(net_total),
            "tax_total": str(tax_total),
            "avg_ticket_gross": str(avg_ticket_gross),
            "avg_ticket_net": str(avg_ticket_net),
            "hourly_breakdown": hourly_breakdown,
            "top_products": top_products,
            "recent_tickets": recent_tickets,
            "truncated": truncated,
            "is_fiscal_auditable": ticket_count > 0,
            "data_trust_tier": "VERIFIED",
            "allowed_refs": allowed_refs,
        }

    # ------------------------------------------------------------------
    # Herramienta 4: Horarios, Turnos y Coste Laboral (con RBAC)
    # ------------------------------------------------------------------

    @classmethod
    def query_staff_schedule_and_labor(
        cls,
        restaurant: Any,
        actor_role: str = "OWNER",
    ) -> dict[str, Any]:
        """Ejecuta ``build_efficiency_overview(restaurant)`` y cruza con ``LaborCost`` si no es ``STAFF``."""
        from finance.models import LaborCost, StaffShift
        from finance.services.efficiency_service import build_efficiency_overview
        from pos_integrations.services import UnifiedPOSQueryService

        cls._assert_restaurant(restaurant)
        role = normalize_actor_role(actor_role)

        active_shifts_orm = list(StaffShift.objects.filter(restaurant=restaurant, is_active=True))
        cls._assert_isolation(restaurant, staff_shifts=active_shifts_orm)

        overview = build_efficiency_overview(restaurant)
        allowed_refs: set[tuple[str, str]] = set()
        formatted_shifts: list[dict[str, Any]] = []
        total_potential_saving = _ZERO

        for s in overview.get("shifts", []):
            sid = str(s["id"])
            allowed_refs.add(("Shift", sid))
            saving_dec = _q2(s.get("saving_eur", 0))
            total_potential_saving += saving_dec
            original_range = s.get("original_hours_label") or f"{s['start_time']} - {s['end_time']}"
            optimized_range = (
                s.get("optimized_hours_label")
                or f"{s['optimized_start']} - {s['optimized_end']}"
            )
            shift_entry: dict[str, Any] = {
                "id": int(s["id"]),
                "ref": f"Shift#{sid}",
                "staff_label": s["staff_label"],
                "role": s["role"],
                "original": original_range,
                "original_hours_label": original_range,
                "optimized_start": s["optimized_start"],
                "optimized_end": s["optimized_end"],
                "optimized_hours_label": optimized_range,
                "saving_eur": None if role == "STAFF" else str(saving_dec),
                "status": s["status"],
            }
            if role != "STAFF":
                shift_entry["hourly_cost"] = str(_q2(s.get("hourly_cost", 0)))
            formatted_shifts.append(shift_entry)

        labor_payload: dict[str, Any]
        if role == "STAFF":
            # RBAC estricto: STAFF nunca consulta ni recibe LaborCost (nóminas/SS).
            labor_payload = dict(RESTRICTED_STAFF_RESPONSE)
        else:
            last_30d = timezone.localdate() - timedelta(days=30)
            labor_rows = list(
                LaborCost.objects.filter(restaurant=restaurant).order_by("-period_start", "-id")[:24]
            )
            cls._assert_isolation(restaurant, labor_costs=labor_rows)

            recent_rows = [lc for lc in labor_rows if lc.period_end >= last_30d]
            total_gross = _ZERO
            total_ss = _ZERO
            total_other = _ZERO
            total_rev_declared = _ZERO
            by_category: dict[str, Decimal] = {}

            for lc in recent_rows:
                g = _q2(lc.gross_salary)
                ss = _q2(lc.social_security_cost)
                oth = _q2(lc.other_costs)
                total_gross += g
                total_ss += ss
                total_other += oth
                if lc.total_revenue_period:
                    total_rev_declared += _q2(lc.total_revenue_period)
                cat_total = g + ss + oth
                by_category[lc.labor_category] = by_category.get(lc.labor_category, _ZERO) + cat_total

            total_labor = _q2(total_gross + total_ss + total_other)
            pos_30d = UnifiedPOSQueryService.get_sales_summary(
                restaurant, start_dt=timezone.now() - timedelta(days=30)
            )
            ref_revenue = pos_30d["net_total"] if pos_30d["net_total"] > _ZERO else total_rev_declared
            labor_ratio = (
                _q2((total_labor / ref_revenue) * _HUNDRED)
                if recent_rows and ref_revenue > _ZERO
                else None
            )

            labor_payload = {
                "restricted": False,
                "records_count": len(recent_rows),
                "historical_records_count": len(labor_rows),
                "total_gross_salary": str(_q2(total_gross)),
                "total_social_security": str(_q2(total_ss)),
                "total_other_costs": str(_q2(total_other)),
                "total_labor_cost": str(total_labor),
                "reference_revenue": str(_q2(ref_revenue)),
                "labor_cost_ratio_pct": str(labor_ratio) if labor_ratio is not None else None,
                "by_category": {k: str(_q2(v)) for k, v in by_category.items()},
            }

        has_verified_staff_data = bool(formatted_shifts) or (
            role != "STAFF" and labor_payload.get("records_count", 0) > 0
        )

        return {
            "tool": "query_staff_schedule_and_labor",
            "kpis": overview.get("kpis", {}),
            "sales_source": overview.get("sales_source", "none"),
            "total_potential_saving_eur": None if role == "STAFF" else str(_q2(total_potential_saving)),
            "shifts": formatted_shifts,
            "raw_overview_shifts": overview.get("shifts", []),
            "labor_cost": labor_payload,
            "is_fiscal_auditable": has_verified_staff_data,
            "data_trust_tier": "VERIFIED",
            "allowed_refs": allowed_refs,
        }

    # ------------------------------------------------------------------
    # Herramienta 5: Escudo Fiscal Anti-HERMES y Alertas
    # ------------------------------------------------------------------

    @classmethod
    def query_fiscal_shield_and_alerts(
        cls,
        restaurant: Any,
        actor_role: str = "OWNER",
    ) -> dict[str, Any]:
        """Ejecuta ``build_fiscal_projection`` (solo no-``STAFF``) y lista ``Alert`` activas."""
        from finance.models import Alert, FiscalConfig
        from finance.services.fiscal_service import build_fiscal_projection

        cls._assert_restaurant(restaurant)
        role = normalize_actor_role(actor_role)

        alerts_qs = filter_alerts_for_role(
            Alert.objects.filter(restaurant=restaurant, is_dismissed=False).order_by(
                "-created_at", "-id"
            ),
            role,
        )

        alerts = list(alerts_qs[:30])
        cls._assert_isolation(restaurant, alerts=alerts)

        allowed_refs: set[tuple[str, str]] = set()
        alert_rows: list[dict[str, Any]] = []
        for alert in alerts:
            aid = str(alert.pk)
            allowed_refs.add(("Alert", aid))
            alert_rows.append(
                {
                    "id": alert.pk,
                    "ref": f"Alert#{aid}",
                    "type": alert.type,
                    "severity": alert.severity,
                    "title": alert.title or alert.get_type_display(),
                    "description": alert.description,
                    "action_suggestion": alert.action_suggestion,
                    "created_at": alert.created_at.date().isoformat() if alert.created_at else "",
                }
            )

        if role == "STAFF":
            return {
                "tool": "query_fiscal_shield_and_alerts",
                "restricted": True,
                "reason": "STAFF_RBAC_RESTRICTED",
                "fiscal_projection": dict(RESTRICTED_STAFF_RESPONSE),
                "alerts": alert_rows,
                "alerts_count": len(alert_rows),
                "is_fiscal_auditable": False,
                "allowed_refs": allowed_refs,
            }

        cfg_list = list(FiscalConfig.objects.filter(restaurant=restaurant))
        cls._assert_isolation(restaurant, fiscal_configs=cfg_list)

        projection = build_fiscal_projection(restaurant)
        has_fiscal_data = projection["month"]["has_data"] or projection["quarter"]["has_data"]
        return {
            "tool": "query_fiscal_shield_and_alerts",
            "restricted": False,
            "fiscal_projection": projection,
            "alerts": alert_rows,
            "alerts_count": len(alert_rows),
            "is_fiscal_auditable": has_fiscal_data,
            "data_trust_tier": "VERIFIED",
            "allowed_refs": allowed_refs,
        }

    # ------------------------------------------------------------------
    # Herramienta 6: Bancos, Tesorería y Conciliación (Plaid / PSD2)
    # ------------------------------------------------------------------

    @classmethod
    def query_bank_cashflow_and_reconciliation(
        cls,
        restaurant: Any,
        days: int = 30,
        actor_role: str = "OWNER",
    ) -> dict[str, Any]:
        """Consulta ``BankConnection`` y ``BankTransaction`` (bloqueado para ``STAFF``)."""
        from finance.models import BankConnection, BankTransaction

        cls._assert_restaurant(restaurant)
        role = normalize_actor_role(actor_role)
        if role == "STAFF":
            return {
                **RESTRICTED_STAFF_RESPONSE,
                "tool": "query_bank_cashflow_and_reconciliation",
                "allowed_refs": set(),
            }

        connections = list(
            BankConnection.objects.filter(restaurant=restaurant).defer("encrypted_access_token")
        )
        cls._assert_isolation(restaurant, bank_connections=connections)

        all_txs = list(
            BankTransaction.objects.filter(
                connection__restaurant=restaurant,
                is_removed=False,
            )
            .select_related("connection")
            .defer("connection__encrypted_access_token")
            .order_by("-date", "-id")
        )
        cls._assert_isolation(restaurant, bank_transactions=all_txs)

        cutoff = timezone.localdate() - timedelta(days=max(1, days))
        net_balance = _ZERO
        period_inflows = _ZERO
        period_outflows = _ZERO
        orphan_payments: list[dict[str, Any]] = []
        recent_txs: list[dict[str, Any]] = []
        allowed_refs: set[tuple[str, str]] = set()

        for tx in all_txs:
            amt = _q2(tx.amount)
            if tx.connection.is_active:
                net_balance += amt

            is_recent = tx.date >= cutoff
            if is_recent:
                if amt > _ZERO:
                    period_inflows += amt
                elif amt < _ZERO:
                    period_outflows += abs(amt)

            tx_id_str = str(tx.pk)
            ref_tag = f"BankTx#{tx_id_str}"

            is_orphan_charge = amt < _ZERO and tx.invoice_match_id is None
            if is_orphan_charge and len(orphan_payments) < 15:
                allowed_refs.add(("BankTx", tx_id_str))
                orphan_payments.append(
                    {
                        "id": tx.pk,
                        "ref": ref_tag,
                        "date": tx.date.isoformat(),
                        "amount": str(amt),
                        "merchant_name": tx.merchant_name or tx.name,
                        "description": tx.name,
                        "pending": tx.pending,
                    }
                )

            if len(recent_txs) < 20:
                allowed_refs.add(("BankTx", tx_id_str))
                recent_txs.append(
                    {
                        "id": tx.pk,
                        "ref": ref_tag,
                        "date": tx.date.isoformat(),
                        "amount": str(amt),
                        "direction": "INFLOW" if amt >= _ZERO else "OUTFLOW",
                        "merchant_name": tx.merchant_name or tx.name,
                        "description": tx.name,
                        "matched_invoice_id": str(tx.invoice_match_id)[:8]
                        if tx.invoice_match_id
                        else None,
                    }
                )

        period_net_flow = _q2(period_inflows - period_outflows)
        return {
            "tool": "query_bank_cashflow_and_reconciliation",
            "restricted": False,
            "days": days,
            "connections": [
                {
                    "id": c.pk,
                    "institution_name": c.institution_name,
                    "status": c.status,
                    "is_active": c.is_active,
                    "last_sync": c.last_sync.isoformat() if c.last_sync else None,
                }
                for c in connections
            ],
            "total_transactions": len(all_txs),
            "net_balance": str(_q2(net_balance)),
            "period_inflows": str(_q2(period_inflows)),
            "period_outflows": str(_q2(period_outflows)),
            "period_net_flow": str(period_net_flow),
            "orphan_payments_count": sum(
                1 for tx in all_txs if _q2(tx.amount) < _ZERO and tx.invoice_match_id is None
            ),
            "orphan_payments": orphan_payments,
            "recent_transactions": recent_txs,
            "is_fiscal_auditable": len(all_txs) > 0,
            "data_trust_tier": "VERIFIED",
            "allowed_refs": allowed_refs,
        }

    # ------------------------------------------------------------------
    # Herramienta 7: Inventario, Escandallos (Recetas) y Mermas
    # ------------------------------------------------------------------

    @classmethod
    def query_inventory_recipes_and_waste(
        cls,
        restaurant: Any,
        actor_role: str = "OWNER",
    ) -> dict[str, Any]:
        """Consulta ``InventoryItem``, ``Recipe``, ``WasteLog`` y ``build_menu_engineering_overview``."""
        from finance.models import InventoryItem, Recipe, WasteLog
        from finance.services.costs_service import build_menu_engineering_overview

        cls._assert_restaurant(restaurant)

        inv_items = list(
            InventoryItem.objects.filter(restaurant=restaurant).order_by("category", "name")
        )
        recipes_orm = list(Recipe.objects.filter(restaurant=restaurant, is_active=True))
        waste_logs = list(
            WasteLog.objects.filter(restaurant=restaurant)
            .select_related("inventory_item")
            .order_by("-date", "-id")[:20]
        )
        cls._assert_isolation(
            restaurant,
            inventory_items=inv_items,
            recipes=recipes_orm,
            waste_logs=waste_logs,
        )

        overview = build_menu_engineering_overview(restaurant)
        allowed_refs: set[tuple[str, str]] = set()

        recipe_rows: list[dict[str, Any]] = []
        for r in overview.get("recipes", []):
            rid = str(r["id"])
            allowed_refs.add(("Recipe", rid))
            recipe_rows.append(
                {
                    "id": r["id"],
                    "ref": f"Recipe#{rid}",
                    "name": r["name"],
                    "category": r["category"],
                    "sale_price": str(_q2(r["price"])),
                    "theoretical_food_cost": str(_q2(r["food_cost"])),
                    "gross_margin": str(_q2(r["margin"])),
                    "food_cost_pct": str(_q2(r["food_cost_pct"])),
                    "sales_volume": str(_q2(r["sales_volume"])),
                    "bcg_category": r["bcg_category"],
                }
            )

        inventory_rows: list[dict[str, Any]] = []
        low_stock_items: list[dict[str, Any]] = []
        for item in inv_items[:30]:
            iid = str(item.pk)
            allowed_refs.add(("Inventory", iid))
            row = {
                "id": item.pk,
                "ref": f"Inventory#{iid}",
                "name": item.name,
                "category": item.category,
                "unit": item.unit,
                "current_stock": str(_dec(item.current_stock)),
                "min_stock_alert": str(_dec(item.min_stock_alert)),
                "standard_cost": str(_q4(item.standard_cost))
                if item.standard_cost is not None
                else None,
                "total_waste": str(_dec(item.total_waste)),
            }
            inventory_rows.append(row)
            if item.min_stock_alert > Decimal("0") and item.current_stock <= item.min_stock_alert:
                low_stock_items.append(row)

        waste_rows: list[dict[str, Any]] = []
        for wl in waste_logs:
            wid = str(wl.pk)
            allowed_refs.add(("Waste", wid))
            waste_rows.append(
                {
                    "id": wl.pk,
                    "ref": f"Waste#{wid}",
                    "date": wl.date.isoformat(),
                    "item_name": wl.inventory_item.name,
                    "quantity": str(_dec(wl.quantity)),
                    "unit": wl.inventory_item.unit,
                    "reason": wl.reason,
                    "estimated_cost": str(_q2(wl.estimated_cost)),
                }
            )

        return {
            "tool": "query_inventory_recipes_and_waste",
            "food_cost_metric": overview.get("food_cost_metric", {}),
            "waste_summary": overview.get("waste_summary", {}),
            "insight": overview.get("insight", ""),
            "recipes_count": len(recipe_rows),
            "inventory_count": len(inv_items),
            "waste_logs_count": len(waste_rows),
            "low_stock_items": low_stock_items,
            "recipes": recipe_rows,
            "inventory_items": inventory_rows,
            "waste_logs": waste_rows,
            "is_fiscal_auditable": bool(recipe_rows or inv_items or waste_logs),
            "data_trust_tier": "VERIFIED",
            "allowed_refs": allowed_refs,
        }

    # ------------------------------------------------------------------
    # Herramienta 8: Baseline Histórico 3M y Cuota Fair Use
    # ------------------------------------------------------------------

    @classmethod
    def query_historical_baseline_3m_and_quota(
        cls,
        restaurant: Any,
        actor_role: str = "OWNER",
    ) -> dict[str, Any]:
        """Consulta ``MonthlyFinancialBaseline`` (``SELF_DECLARED_BASELINE``) y ``fair_use.get_quota_status``."""
        from billing.services.fair_use import get_quota_status
        from finance.models import MonthlyFinancialBaseline
        from finance.services.baseline_service import compute_3m_summary

        cls._assert_restaurant(restaurant)
        role = normalize_actor_role(actor_role)
        if role == "STAFF":
            return {
                "tool": "query_historical_baseline_3m_and_quota",
                **RESTRICTED_STAFF_RESPONSE,
                "data_trust_tier": "SELF_DECLARED_BASELINE",
                "is_fiscal_auditable": False,
                "summary_3m": dict(RESTRICTED_STAFF_RESPONSE),
                "baselines": dict(RESTRICTED_STAFF_RESPONSE),
                "quota": dict(RESTRICTED_STAFF_RESPONSE),
                "allowed_refs": set(),
            }

        baselines = list(
            MonthlyFinancialBaseline.objects.filter(
                restaurant=restaurant,
                status=MonthlyFinancialBaseline.Status.CONFIRMED,
                is_deleted=False,
            ).order_by("-period_year", "-period_month")[:3]
        )
        cls._assert_isolation(restaurant, baselines=baselines)

        summary_3m = compute_3m_summary(baselines)
        allowed_refs: set[tuple[str, str]] = set()
        baseline_rows: list[dict[str, Any]] = []

        for b in baselines:
            bid = str(b.pk)
            allowed_refs.add(("Baseline", bid))
            baseline_rows.append(
                {
                    "id": b.pk,
                    "ref": f"Baseline#{bid}",
                    "period": f"{b.period_year}-{b.period_month:02d}",
                    "source": b.source,
                    "total_sales": str(_q2(b.total_sales)),
                    "effective_cogs": str(_q2(b.effective_cogs)),
                    "food_cost_ratio": f"{b.food_cost_ratio:.1f}",
                    "total_labor_cost": str(_q2(b.total_labor_cost)),
                    "labor_cost_ratio": f"{b.labor_cost_ratio:.1f}",
                    "prime_cost_ratio": f"{b.prime_cost_ratio:.1f}",
                    "total_opex_cost": str(_q2(b.total_opex_cost)),
                    "break_even_daily": str(_q2(b.break_even_daily)),
                    "opening_days": b.opening_days,
                }
            )

        quota_dict = get_quota_status(restaurant).as_dict()

        return {
            "tool": "query_historical_baseline_3m_and_quota",
            "data_trust_tier": "SELF_DECLARED_BASELINE",
            "is_fiscal_auditable": False,
            "summary_3m": summary_3m,
            "baselines": baseline_rows,
            "quota": quota_dict,
            "allowed_refs": allowed_refs,
        }

    # ------------------------------------------------------------------
    # Ejecutor Multi-Herramienta
    # ------------------------------------------------------------------

    @classmethod
    def execute_domains(
        cls,
        restaurant: Any,
        domains: list[str],
        *,
        query: str = "",
        actor_role: str = "OWNER",
        explicit_domains: list[str] | None = None,
    ) -> dict[str, Any]:
        """Ejecuta de forma segura todas las herramientas requeridas para los dominios."""
        cls._assert_restaurant(restaurant)
        role = normalize_actor_role(actor_role)

        results: dict[str, dict[str, Any]] = {}
        allowed_refs: set[tuple[str, str]] = set()
        raw_shifts: list[dict[str, Any]] = []
        is_fiscal_auditable = False

        # Siempre orden estable de ejecución
        dispatch = {
            "kpi": lambda: cls.get_kpi_and_cash_summary(restaurant, actor_role=role),
            "invoices": lambda: cls.query_invoices_and_suppliers(
                restaurant, query=query, actor_role=role
            ),
            "pos": lambda: cls.query_pos_sales_and_products(restaurant, actor_role=role),
            "staff": lambda: cls.query_staff_schedule_and_labor(restaurant, actor_role=role),
            "fiscal": lambda: cls.query_fiscal_shield_and_alerts(restaurant, actor_role=role),
            "bank": lambda: cls.query_bank_cashflow_and_reconciliation(restaurant, actor_role=role),
            "inventory": lambda: cls.query_inventory_recipes_and_waste(restaurant, actor_role=role),
            "baseline": lambda: cls.query_historical_baseline_3m_and_quota(
                restaurant, actor_role=role
            ),
        }

        for domain in domains:
            fn = dispatch.get(domain)
            if fn is None:
                continue
            res = fn()
            results[domain] = res
            allowed_refs.update(res.get("allowed_refs") or set())
            if domain == "staff":
                raw_shifts = res.get("raw_overview_shifts") or []
            if res.get("is_fiscal_auditable") is True:
                is_fiscal_auditable = True

        effective_explicit = (
            explicit_domains
            if explicit_domains is not None
            else [d for d in domains if d != "kpi"]
        )
        if effective_explicit and all(d in {"baseline", "quota"} for d in effective_explicit):
            is_fiscal_auditable = False

        return {
            "results": results,
            "allowed_refs": allowed_refs,
            "raw_shifts": raw_shifts,
            "is_fiscal_auditable": is_fiscal_auditable,
        }


__all__ = [
    "CFOToolRegistry",
    "RESTRICTED_STAFF_RESPONSE",
    "SENSITIVE_ALERT_TYPES",
    "filter_alerts_for_role",
    "normalize_actor_role",
]

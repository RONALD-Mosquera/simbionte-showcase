"""
ai_core/services/rag_service.py
--------------------------------
Recuperación de contexto del restaurante (RAG) para inyección en LLMs.

ALCANCE REAL DE ESTE MÓDULO
---------------------------
El plan original del Ticket 2.1 prometía "filtrado híbrido" con ranking por
"relevancia semántica". El proyecto **no tiene modelo de embeddings, ni almacén
vectorial, ni pgvector** (verificado: 0 referencias en el repositorio). Prometer
ranking semántico sin esa infraestructura habría producido un módulo que no
compila o, peor, un ranking falso.

Este módulo implementa recuperación **determinista y auditable**:

  * **Facturas**: las N más recientes del tenant, opcionalmente filtradas por proveedor.
  * **Ventas TPV**: los N tickets más recientes del tenant.
  * Ambas acotadas por fecha y por número de elementos.

Es determinista, testeable y suficiente para el caso de uso real (dar contexto
financiero reciente al CFO IA). El ranking semántico es un ticket propio: requiere
elegir modelo de embeddings y desplegar almacén vectorial.

⚠️ AISLAMIENTO ENTRE TENANTS — LECTURA OBLIGATORIA
--------------------------------------------------
Hay **dos rutas de tenancy distintas** en el esquema de datos, y confundirlas
produce una fuga de datos entre clientes:

  * ``Invoice`` → FK directa a ``Restaurant``. Filtro: ``restaurant=...``
  * ``POSSaleRecord`` → FK a ``POSConnection`` → FK a ``CustomUser`` (``owner``).
    **``POSConnection`` NO tiene FK a ``Restaurant``.** El filtro correcto es
    ``connection__user=restaurant.owner``.

Un RAG que filtrase el TPV por ``restaurant_id`` (como especificaba el plan
original) **no aislaría nada**: devolvería los tickets de todos los locales del
sistema. Ver ``ai_core/tests/test_rag_caching.py::TenantIsolationTests``.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta

from django.utils import timezone

from .prompt_builder import (
    TAG_HISTORICAL_BASELINE,
    TAG_INVOICES,
    TAG_POS_SALES,
    TAG_TENANT_PROFILE,
    TenantProfile,
    decimal_to_str,
    sanitize_untrusted_for_prompt,
    wrap_xml,
)
from .token_budget import ContextSection

logger = logging.getLogger("ai_core.rag")


class TenantIsolationError(RuntimeError):
    """Se ha detectado una fila que no pertenece al tenant solicitado.

    Es una condición de seguridad, no un bug recuperable: se aborta la
    recuperación en lugar de enviar datos de otro cliente al LLM.
    """


@dataclass
class RetrievalConfig:
    """Límites de recuperación. Valores conservadores por defecto."""

    max_invoices: int = 15
    max_pos_sales: int = 15
    max_baselines: int = 3
    lookback_days: int = 90
    max_line_items_per_invoice: int = 8


class RestaurantRAGService:
    """Recupera contexto financiero de un restaurante para inyectarlo en el prompt."""

    def __init__(self, config: RetrievalConfig | None = None) -> None:
        self.config = config or RetrievalConfig()

    # ─────────────────────────────────────────────────────────────────────
    # API PÚBLICA
    # ─────────────────────────────────────────────────────────────────────

    def retrieve_relevant_context(
        self,
        restaurant_id: int,
        query: str = "",
        top_k: int | None = None,
    ) -> list[ContextSection]:
        """Devuelve las secciones de contexto dinámico del tenant.

        Args:
            restaurant_id: Tenant. **Toda** consulta se filtra por él.
            query: Texto libre del usuario. Se usa para filtrar por nombre de
                proveedor cuando menciona uno conocido (recuperación léxica, no
                semántica). Vacío = sin filtro.
            top_k: Sobrescribe ``max_invoices``.

        Returns:
            Lista de :class:`ContextSection` con ``kind='dynamic'`` y ``priority``
            creciente según antigüedad (los más viejos se descartan primero).

        Raises:
            TenantIsolationError: Si la verificación de aislamiento detecta filas ajenas.
        """
        profile = self._load_profile(restaurant_id)
        invoices = self._fetch_invoices(restaurant_id, query, top_k)
        sales = self._fetch_pos_sales(restaurant_id)
        baselines = self._fetch_historical_baselines(restaurant_id)

        self._assert_isolation(restaurant_id, profile, invoices, sales, baselines=baselines)

        sections: list[ContextSection] = []
        if invoices:
            sections.append(self._render_invoices(invoices))
        if sales:
            sections.append(self._render_pos_sales(sales))
        if baselines:
            sections.append(self._render_historical_baselines(baselines))

        logger.debug(
            "[RAG] tenant=%s · %d facturas · %d tickets TPV · %d baselines 3M · query=%r",
            restaurant_id, len(invoices), len(sales), len(baselines), query[:40],
        )
        return sections

    def retrieve_as_prompt_block(self, restaurant_id: int, query: str = "") -> str:
        """Igual que :meth:`retrieve_relevant_context` pero devuelve el XML ya unido."""
        return "\n\n".join(s.content for s in self.retrieve_relevant_context(restaurant_id, query))

    def get_tenant_profile(self, restaurant_id: int) -> TenantProfile:
        """Perfil estable del local (bloque [2] del prompt)."""
        return self._load_profile(restaurant_id)

    # ─────────────────────────────────────────────────────────────────────
    # CARGA
    # ─────────────────────────────────────────────────────────────────────

    def _load_profile(self, restaurant_id: int) -> TenantProfile:
        from users.models import Restaurant

        try:
            restaurant = Restaurant.objects.select_related("owner").get(pk=restaurant_id)
        except Restaurant.DoesNotExist as exc:
            raise TenantIsolationError(
                f"El restaurante {restaurant_id} no existe. No se recupera contexto sin tenant válido."
            ) from exc

        targets = self._load_targets(restaurant)

        return TenantProfile(
            restaurant_id=restaurant.pk,
            name=restaurant.name,
            tax_id=restaurant.tax_id or "",
            city=restaurant.city or "",
            is_pro=restaurant.is_pro,
            **targets,
        )

    @staticmethod
    def _load_targets(restaurant) -> dict[str, float | None]:
        """Objetivos de margen declarados por el local, si tiene configuración IA."""
        config = getattr(restaurant, "ai_config", None)
        if config is None:
            return {}
        return {
            "food_cost_target_min": config.food_cost_target_min,
            "food_cost_target_max": config.food_cost_target_max,
            "labor_cost_target_min": config.labor_cost_target_min,
            "labor_cost_target_max": config.labor_cost_target_max,
        }

    def _fetch_invoices(self, restaurant_id: int, query: str, top_k: int | None):
        from finance.models import Invoice

        limit = top_k or self.config.max_invoices
        cutoff = timezone.now().date() - timedelta(days=self.config.lookback_days)

        qs = (
            Invoice.objects.filter(
                restaurant_id=restaurant_id,
                status=Invoice.Status.PROCESSED,
            )
            .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
            .filter(self._invoice_date_filter(cutoff))
            .defer("ocr_raw_text")
            .prefetch_related("line_items")
            .order_by("-date", "-id")
        )

        supplier_hint = self._supplier_hint(query)
        if supplier_hint:
            qs = qs.filter(supplier__icontains=supplier_hint)

        return list(qs[:limit])

    @staticmethod
    def _invoice_date_filter(cutoff: date):
        """Facturas dentro de la ventana temporal; las sin fecha también entran."""
        from django.db.models import Q

        return Q(date__gte=cutoff) | Q(date__isnull=True)

    def _fetch_pos_sales(self, restaurant_id: int):
        """Ventas TPV del tenant (``POSSaleRecord`` + ``POSReceipt`` no conciliados).

        ⚠️ ``POSConnection`` cuelga de ``CustomUser``, no de ``Restaurant``. El
        filtro por ``connection__user`` es la ÚNICA forma correcta de aislar el TPV.
        """
        from pos_integrations.models import POSConnection, POSReceipt, POSSaleRecord
        from users.models import Restaurant

        owner_id = (
            Restaurant.objects.filter(pk=restaurant_id).values_list("owner_id", flat=True).first()
        )
        if owner_id is None:
            return []

        cutoff = timezone.now() - timedelta(days=self.config.lookback_days)
        limit = self.config.max_pos_sales

        sale_records = list(
            POSSaleRecord.objects.select_related("connection")
            .defer(
                "connection___api_key",
                "connection___access_token",
                "connection___refresh_token",
            )
            .filter(connection__user_id=owner_id, fecha__gte=cutoff)
            .order_by("-fecha")[:limit]
        )

        existing_poster_tickets = POSSaleRecord.objects.filter(
            connection__user_id=owner_id,
            connection__provider_name=POSConnection.Provider.POSTER,
        ).values_list("ticket_number", flat=True)
        receipts = list(
            POSReceipt.objects.filter(
                tenant_id=restaurant_id,
                is_reconciled=False,
                closed_at__gte=cutoff,
            )
            .exclude(poster_transaction_id__in=existing_poster_tickets)
            .order_by("-closed_at")[:limit]
        )

        if not receipts:
            return sale_records

        combined: list[POSSaleRecord | POSReceipt] = [*sale_records, *receipts]
        combined.sort(
            key=lambda obj: obj.fecha if isinstance(obj, POSSaleRecord) else obj.closed_at,
            reverse=True,
        )
        return combined[:limit]

    def _fetch_historical_baselines(self, restaurant_id: int):
        """Carga hasta 3 meses confirmados del baseline histórico (SELF_DECLARED_BASELINE)."""
        from finance.models import MonthlyFinancialBaseline

        qs = MonthlyFinancialBaseline.objects.filter(
            restaurant_id=restaurant_id,
            status=MonthlyFinancialBaseline.Status.CONFIRMED,
            is_deleted=False,
        ).order_by("-period_year", "-period_month")
        return list(qs[: self.config.max_baselines])

    # ─────────────────────────────────────────────────────────────────────
    # VERIFICACIÓN DE AISLAMIENTO
    # ─────────────────────────────────────────────────────────────────────

    @staticmethod
    def _assert_isolation(restaurant_id, profile, invoices, sales, baselines=None) -> None:
        """Defensa en profundidad: comprueba que ninguna fila es de otro tenant.

        Los filtros ORM ya lo garantizan, pero un fallo silencioso en una consulta
        futura (un ``.union()``, un ``extra()``, un cambio de relación) convertiría
        esto en una fuga de datos entre clientes. Verificarlo cuesta microsegundos
        y convierte una fuga silenciosa en una excepción ruidosa.
        """
        if profile.restaurant_id != restaurant_id:
            raise TenantIsolationError(
                f"El perfil cargado pertenece al tenant {profile.restaurant_id}, "
                f"no al {restaurant_id} solicitado."
            )

        for invoice in invoices:
            if invoice.restaurant_id != restaurant_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en factura {invoice.pk}: pertenece a "
                    f"{invoice.restaurant_id}, se solicitó {restaurant_id}."
                )

        # El TPV se valida por la ruta real de tenancy.
        from users.models import Restaurant

        owner_id = (
            Restaurant.objects.filter(pk=restaurant_id).values_list("owner_id", flat=True).first()
        )
        for sale in sales:
            if hasattr(sale, "tenant_id"):
                if sale.tenant_id != restaurant_id:
                    raise TenantIsolationError(
                        f"Fuga de tenant detectada en recibo TPV {sale.pk}: pertenece al "
                        f"restaurante {sale.tenant_id}, se solicitó {restaurant_id}."
                    )
            elif sale.connection.user_id != owner_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en ticket TPV {sale.pk}: la conexión "
                    f"pertenece al usuario {sale.connection.user_id}, no al propietario "
                    f"{owner_id} del restaurante {restaurant_id}."
                )

        for baseline in baselines or []:
            if baseline.restaurant_id != restaurant_id:
                raise TenantIsolationError(
                    f"Fuga de tenant detectada en baseline histórico {baseline.pk}: pertenece a "
                    f"{baseline.restaurant_id}, se solicitó {restaurant_id}."
                )

    # ─────────────────────────────────────────────────────────────────────
    # RENDERIZADO
    # ─────────────────────────────────────────────────────────────────────

    def _render_invoices(self, invoices) -> ContextSection:
        rows = [self._render_invoice(inv) for inv in invoices]
        # priority: la factura más antigua se descarta primero.
        # La lista viene ordenada de más reciente a más antigua.
        content = wrap_xml(TAG_INVOICES, "\n".join(rows))
        return ContextSection(
            name="relevant_invoices",
            content=content,
            kind="dynamic",
            priority=len(invoices),
        )

    def _render_invoice(self, invoice) -> str:
        supplier = (
            sanitize_untrusted_for_prompt(invoice.supplier or "Proveedor desconocido", max_length=255)
            or "Proveedor desconocido"
        )
        supplier_tax_id = (
            sanitize_untrusted_for_prompt(invoice.supplier_tax_id, max_length=64)
            if invoice.supplier_tax_id
            else ""
        )
        invoice_number = (
            sanitize_untrusted_for_prompt(invoice.invoice_number or "s/n", max_length=120)
            or "s/n"
        )
        header = (
            f"- [{invoice.date.isoformat() if invoice.date else 'sin fecha'}] "
            f"{supplier}"
            f"{f' (CIF {supplier_tax_id})' if supplier_tax_id else ''} · "
            f"Factura {invoice_number} · "
            f"Base {decimal_to_str(invoice.subtotal_amount)} € · "
            f"IVA {decimal_to_str(invoice.tax_amount)} € · "
            f"Total {decimal_to_str(invoice.total_amount)} €"
        )

        items = list(invoice.line_items.all())[: self.config.max_line_items_per_invoice]
        if not items:
            return header

        lines = [
            f"    · {sanitize_untrusted_for_prompt(item.product_name, max_length=255)}: "
            f"{decimal_to_str(item.quantity)} {sanitize_untrusted_for_prompt(item.unit, max_length=32)} "
            f"× {decimal_to_str(item.unit_price)} € = {decimal_to_str(item.total_price)} €"
            for item in items
        ]
        return "\n".join([header, *lines])

    def _render_pos_sales(self, sales) -> ContextSection:
        from pos_integrations.services import PosterClient, UnifiedPOSQueryService

        dummy_poster: PosterClient | None = None
        rows = []
        for sale in sales:
            if hasattr(sale, "tenant_id"):
                if dummy_poster is None:
                    dummy_poster = PosterClient(connection=None)
                extracted = UnifiedPOSQueryService._extract_receipt_normalized_data(
                    sale, dummy_poster
                )
                ticket_num = sanitize_untrusted_for_prompt(
                    extracted["ticket_number"], max_length=120
                )
                fecha_val = extracted["fecha"]
                total_val = extracted["total"]
                tax_val = extracted["total_tax"]
                raw_items = extracted["line_items"]
            else:
                ticket_num = sanitize_untrusted_for_prompt(sale.ticket_number, max_length=120)
                fecha_val = sale.fecha
                total_val = sale.total
                tax_val = sale.total_tax
                raw_items = sale.line_items

            date_str = fecha_val.date().isoformat() if hasattr(fecha_val, "date") else str(fecha_val)[:10]
            ticket = (
                f"- [{date_str}] Ticket {ticket_num} · "
                f"Total {decimal_to_str(total_val)} € · IVA {decimal_to_str(tax_val)} €"
            )
            products = self._summarize_line_items(raw_items)
            rows.append(f"{ticket}\n    · {products}" if products else ticket)

        content = wrap_xml(TAG_POS_SALES, "\n".join(rows))
        return ContextSection(
            name="relevant_pos_sales",
            content=content,
            kind="dynamic",
            priority=len(sales),
        )

    def _render_historical_baselines(self, baselines) -> ContextSection:
        rows = [
            "origen=SELF_DECLARED_BASELINE (no auditado fiscalmente) · Datos históricos declarados manualmente por el propietario:"
        ]
        for b in baselines:
            rows.append(
                f"- [{b.period_year}-{b.period_month:02d}] Fuente {b.source} · "
                f"Ventas netas {decimal_to_str(b.total_sales)} € · "
                f"COGS efectivo {decimal_to_str(b.effective_cogs)} € ({b.food_cost_ratio:.1f}%) · "
                f"Personal {decimal_to_str(b.total_labor_cost)} € ({b.labor_cost_ratio:.1f}%) · "
                f"Prime Cost {b.prime_cost_ratio:.1f}% · "
                f"OPEX {decimal_to_str(b.total_opex_cost)} € · "
                f"Break-even diario {decimal_to_str(b.break_even_daily)} € · "
                f"Días apertura {b.opening_days}"
            )

        content = wrap_xml(TAG_HISTORICAL_BASELINE, "\n".join(rows))
        return ContextSection(
            name="historical_baseline_3m",
            content=content,
            kind="dynamic",
            priority=100,
        )

    @staticmethod
    def _summarize_line_items(line_items) -> str:
        """Resume las líneas del ticket. Los tickets pueden tener 50+ líneas y
        saturarían el presupuesto sin aportar señal proporcional."""
        if not isinstance(line_items, list) or not line_items:
            return ""
        names = []
        for item in line_items[:10]:
            if isinstance(item, dict):
                raw_name = item.get("nombre") or item.get("product_name") or "?"
                name = sanitize_untrusted_for_prompt(raw_name, max_length=200) or "?"
                qty = item.get("cantidad") or item.get("quantity") or 1
                names.append(f"{name} ×{qty}")
        extra = len(line_items) - 10
        summary = ", ".join(names)
        return f"{summary} (+{extra} más)" if extra > 0 else summary

    # ─────────────────────────────────────────────────────────────────────
    # UTILIDADES
    # ─────────────────────────────────────────────────────────────────────

    @staticmethod
    def _supplier_hint(query: str) -> str:
        """Extrae un posible nombre de proveedor de la consulta del usuario."""
        return extract_supplier_hint(query)


def extract_supplier_hint(query: str) -> str:
    """Extrae un posible nombre de proveedor de la consulta del usuario.

    Recuperación léxica simple: si el usuario escribe "¿cuánto gasté en Makro?",
    se filtra por facturas cuyo proveedor contenga "Makro".
    """
    if not query:
        return ""

    known = re.findall(
        r"(?:en|de|con|a|para)\s+([A-ZÁÉÍÓÚÑ][\wáéíóúñ&.\-]*(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ&.\-]*)*)",
        query,
    )
    if not known:
        return ""

    candidate = known[0].strip()
    if len(candidate) < 3 or candidate.lower() in {"que", "cual", "cuanto", "como"}:
        return ""
    return candidate


__all__ = [
    "RestaurantRAGService",
    "RetrievalConfig",
    "TenantIsolationError",
    "TAG_TENANT_PROFILE",
    "extract_supplier_hint",
]

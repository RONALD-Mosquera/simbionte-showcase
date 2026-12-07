from __future__ import annotations

import logging
import random
import re
import unicodedata
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from finance.models import Alert, BankTransaction, Invoice, InvoiceLineItem

logger = logging.getLogger(__name__)


def analyze_invoice(invoice_id):
    """
    Main entry point for the AI CFO logic.
    1. Simulates OCR extraction (ONLY if USE_SANDBOX_MOCKS is True).
    2. Runs behavioral heuristics.
    3. Generates prescriptives Nudges (Alerts).
    """
    try:
        invoice = Invoice.objects.get(id=invoice_id)
        logger.info("AI CFO analyzing invoice %s for restaurant %s", invoice_id, getattr(invoice, "restaurant_id", None))

        # 1. Simulate OCR/Data Extraction (Gated strictly to Sandbox/Mocks)
        if invoice.status == Invoice.Status.PENDING_OCR:
            if getattr(settings, "USE_SANDBOX_MOCKS", False):
                simulate_ocr_extraction(invoice)
                invoice.status = Invoice.Status.PROCESSED
                invoice.save()
            else:
                logger.info(
                    "[AI CFO] Factura %s en PENDING_OCR en modo PRODUCCIÓN. Esperando worker asíncrono OCR (Gemini Flash).",
                    invoice_id,
                )
                return False

        # 2. Deduplication Check (Hybrid Mode)
        duplicate_found = check_and_handle_duplicates(invoice)
        if duplicate_found:
            return True  # Stop processing if it was merged into another invoice

        # 3. Heuristic Analysis (The "Behavioral Economics" part)
        check_sleeping_dogs(invoice)
        check_price_spikes(invoice)
        check_fraud(invoice)

        return True

    except Invoice.DoesNotExist:
        logger.warning("Invoice %s does not exist during AI CFO analysis", invoice_id)
        return False


def check_and_handle_duplicates(new_invoice):
    """
    Checks if there's an existing invoice that matches this one (Hybrid Mode).
    Matching criteria: Same Restaurant, Same Total Amount (+/- 1%), Same Date (+/- 1 day).
    """
    if not new_invoice.total_amount or not new_invoice.date:
        return False
    if new_invoice.tax_match_status == Invoice.TaxMatchStatus.MISMATCH:
        return False

    # Define range for Amount (+/- 1%)
    min_amount = new_invoice.total_amount * Decimal("0.99")
    max_amount = new_invoice.total_amount * Decimal("1.01")

    # Define range for Date (+/- 1 day)
    min_date = new_invoice.date - timedelta(days=1)
    max_date = new_invoice.date + timedelta(days=1)
    candidates = (
        Invoice.objects.filter(
            restaurant=new_invoice.restaurant,
            total_amount__range=(min_amount, max_amount),
            date__range=(min_date, max_date),
        )
        .exclude(id=new_invoice.id)
        .exclude(status=Invoice.Status.DUPLICATE)
        .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
    )

    existing_invoice = candidates.first()
    if existing_invoice is not None:
        # LOGIC:
        # If New is MANUAL and Existing is TPV -> Merge (Enhance TPV with Manual Image)
        # If New is TPV and Existing is MANUAL -> Merge (Enhance Manual with TPV Bank Confirmation)
        # If same source -> Mark New as Duplicate

        if new_invoice.source in (Invoice.Source.MANUAL, Invoice.Source.WHATSAPP) and existing_invoice.source == Invoice.Source.TPV:
            # Enhanced Merge: Update Existing TPV invoice with Manual details
            if hasattr(new_invoice, "image_file") and new_invoice.image_file:
                existing_invoice.image_file = new_invoice.image_file
            elif hasattr(new_invoice, "file") and new_invoice.file:
                existing_invoice.file = new_invoice.file
            existing_invoice.supplier = new_invoice.supplier  # Manual supplier usually better
            existing_invoice.source = Invoice.Source.HYBRID
            existing_invoice.is_merged = True
            existing_invoice.save()

            # Mark new one as Duplicate
            new_invoice.status = Invoice.Status.DUPLICATE
            new_invoice.save()

            # Create Alert
            _create_alert_and_notify(
                restaurant=new_invoice.restaurant,
                invoice=existing_invoice,
                alert_type=Alert.AlertType.OPPORTUNITY,
                severity=Alert.Severity.LOW,
                description=(
                    f"🔄 Fusión Inteligente: Factura manual de {new_invoice.supplier} "
                    f"vinculada con movimiento bancario de {existing_invoice.total_amount}€."
                ),
            )
            return True

        elif new_invoice.source == Invoice.Source.TPV and existing_invoice.source in (Invoice.Source.MANUAL, Invoice.Source.WHATSAPP):
            # Similar logic, keep the Manual one but confirm it
            existing_invoice.source = Invoice.Source.HYBRID
            existing_invoice.is_merged = True
            existing_invoice.save()

            new_invoice.status = Invoice.Status.DUPLICATE
            new_invoice.save()

            return True

    return False


def simulate_ocr_extraction(invoice):
    """
    Simulates extracting data from the uploaded image with enriched logic.
    Populates supplier, total_amount, and creates dummy line items.
    """
    SUPPLIER_CATALOG = {
        "Makro": [
            ("Aceite de Girasol 25L", Decimal("35.00"), 0.10),
            ("Arroz Bomba 5kg", Decimal("12.50"), 0.10),
            ("Detergente Industrial", Decimal("45.00"), 0.21),
        ],
        "Frutas Hnos. Pepe": [
            ("Tomate Pera", Decimal("1.20"), 0.04),
            ("Lechuga Iceberg", Decimal("0.85"), 0.04),
            ("Limones", Decimal("1.60"), 0.04),
            ("Cebolla Blanca", Decimal("0.90"), 0.04),
        ],
        "Carnicería Central": [
            ("Solomillo Vacuno", Decimal("22.50"), 0.10),
            ("Hamburguesa Premium", Decimal("1.85"), 0.10),
            ("Pechuga de Pollo", Decimal("6.50"), 0.10),
        ],
        "Bebidas Express": [
            ("Refresco Cola Pack 24", Decimal("18.00"), 0.21),
            ("Cerveza Lager Barril 50L", Decimal("85.00"), 0.21),
            ("Vino Tinto Casa", Decimal("4.50"), 0.21),
        ],
    }

    # 1. Identify Supplier
    if not invoice.supplier:
        invoice.supplier = random.choice(list(SUPPLIER_CATALOG.keys()))  # noqa: S311

    supplier_name = invoice.supplier
    # Fallback if supplier not in catalog
    items_pool = SUPPLIER_CATALOG.get(supplier_name, SUPPLIER_CATALOG["Makro"])

    # 2. Simulate Date (randomly recent)
    if not invoice.date:
        days_ago = random.randint(0, 3)  # noqa: S311
        invoice.date = (timezone.now() - timezone.timedelta(days=days_ago)).date()

    # 3. Generate Transactions with price/qty jitter
    total_tax = Decimal("0.00")
    total_net = Decimal("0.00")

    # Pick a random number of items from the pool
    num_items = random.randint(2, min(5, len(items_pool)))  # noqa: S311
    selected_items = random.sample(items_pool, num_items)

    for prod_name, base_price, tax_rate in selected_items:
        # Add slight price variation +/- 5%
        jitter = Decimal(str(random.uniform(0.95, 1.05)))  # noqa: S311
        unit_price = (base_price * jitter).quantize(Decimal("0.01"))

        # Random quantity
        quantity = Decimal(str(random.randint(1, 20)))  # noqa: S311

        line_total = (unit_price * quantity).quantize(Decimal("0.01"))

        InvoiceLineItem.objects.create(
            invoice=invoice,
            product_name=prod_name,
            quantity=quantity,
            unit_price=unit_price,
            total_price=line_total,
        )
        total_net += line_total
        total_tax += (line_total * Decimal(str(tax_rate))).quantize(Decimal("0.01"))

    # Final Save
    invoice.subtotal_amount = total_net
    invoice.tax_amount = total_tax
    invoice.total_amount = total_net + total_tax
    invoice.save()


def _dispatch_critical_alert_whatsapp(alert: Alert) -> None:
    """Despacha de forma resiliente la alerta CRITICAL saliente hacia n8n/WhatsApp."""
    if alert.severity != Alert.Severity.CRITICAL:
        return
    if not (getattr(settings, "N8N_CRITICAL_ALERT_WEBHOOK_URL", "") or "").strip():
        return
    from finance.tasks import send_critical_alert_whatsapp_task
    from utils.helpers import safe_celery_delay

    safe_celery_delay(send_critical_alert_whatsapp_task, alert.id)


def _create_alert_and_notify(
    *,
    restaurant: Any,
    invoice: Invoice | None,
    alert_type: str,
    severity: str,
    description: str,
    title: str = "",
) -> Alert:
    """Crea la alerta en BD y despacha notificación WhatsApp si su severidad es CRITICAL."""
    alert = Alert.objects.create(
        restaurant=restaurant,
        invoice=invoice,
        type=alert_type,
        severity=severity,
        title=title,
        description=description,
    )
    if severity == Alert.Severity.CRITICAL:
        _dispatch_critical_alert_whatsapp(alert)
    return alert


def check_sleeping_dogs(invoice):
    """
    Heuristic: 'Sleeping Dogs'.
    Detects high-risk purchases (perishables) made at suboptimal times (e.g., start of week for immediate consumption items).
    """
    if not invoice.date or not invoice.total_amount or not invoice.supplier:
        return

    is_early_week = invoice.date.weekday() in [0, 1]  # Mon (0), Tue (1)
    is_perishable_supplier = "Frutas" in invoice.supplier or "Carnicería" in invoice.supplier

    if is_early_week and is_perishable_supplier and invoice.total_amount > 200:
        _create_alert_and_notify(
            restaurant=invoice.restaurant,
            invoice=invoice,
            alert_type=Alert.AlertType.MERMA_RISK,
            severity=Alert.Severity.CRITICAL,
            description=(
                f"⚠️ 'Sleeping Dog' detectado: Compra elevada ({invoice.total_amount}€) "
                "de perecederos a inicio de semana. ¿Es necesario tanto stock ahora? Revisa para evitar mermas."
            ),
        )


_LEGAL_FORMS_RE = re.compile(
    r"\b(?:S\.?L\.?U?\.?|S\.?A\.?U?\.?|S\.?C\.?|S\.?COOP\.?|C\.?B\.?|SOCIEDAD\s+LIMITADA|SOCIEDAD\s+ANONIMA)\b"
)
_BANK_STOPWORDS_RE = re.compile(
    r"\b(?:RECIBO|SEPA|ADEUDO|COMPRA|TARJETA|TARJ|PAGO|TRANSFERENCIA|TRANSF|CARGO|DOMICILIADO|FACTURA|FRA|DE|DEL|LA|EL|LOS|LAS|Y)\b"
)
_UNIT_ALIASES: dict[str, str] = {
    "": "ud",
    "u": "ud",
    "ud": "ud",
    "uds": "ud",
    "un": "ud",
    "unidad": "ud",
    "unidades": "ud",
    "kg": "kg",
    "kilo": "kg",
    "kilos": "kg",
    "kgs": "kg",
    "l": "l",
    "lt": "l",
    "litro": "l",
    "litros": "l",
}


def _strip_accents_upper(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).upper()


def _normalize_supplier_text(text: str) -> str:
    """Normaliza razón social / concepto bancario eliminando acentos, formas jurídicas y stopwords."""
    cleaned = _strip_accents_upper(text)
    cleaned = _LEGAL_FORMS_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[^A-Z0-9]+", " ", cleaned)
    without_stop = _BANK_STOPWORDS_RE.sub(" ", cleaned)
    collapsed = re.sub(r"\s+", " ", without_stop).strip()
    return collapsed or re.sub(r"\s+", " ", cleaned).strip()


def _normalize_product_name(text: str) -> str:
    """Normaliza el nombre de producto para comparación histórica agnóstica de idioma/acentos."""
    cleaned = _strip_accents_upper(text).lower()
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _normalize_unit(unit: str | None) -> str:
    raw = (unit or "").strip().lower()
    return _UNIT_ALIASES.get(raw, raw or "ud")


def _supplier_similarity(supplier: str, tx: BankTransaction) -> float:
    """Calcula la similitud léxica [0.0..1.0] entre el proveedor de la factura y el apunte bancario."""
    norm_sup = _normalize_supplier_text(supplier)
    if not norm_sup:
        return 0.0

    sup_tokens = set(norm_sup.split())
    candidate_texts = [
        _normalize_supplier_text(tx.merchant_name or ""),
        _normalize_supplier_text(f"{tx.name} {tx.raw_remittance_info}"),
    ]

    best_score = 0.0
    for target in candidate_texts:
        if not target:
            continue
        seq_ratio = SequenceMatcher(None, norm_sup, target).ratio()
        tgt_tokens = set(target.split())
        if sup_tokens and sup_tokens.issubset(tgt_tokens):
            containment = 0.85 + 0.15 * (len(sup_tokens) / max(len(tgt_tokens), 1))
        elif sup_tokens and tgt_tokens:
            containment = (len(sup_tokens & tgt_tokens) / len(sup_tokens)) * 0.85
        else:
            containment = 0.0
        best_score = max(best_score, seq_ratio, containment)

    return best_score


def reconcile_invoices_with_bank_transactions(restaurant: Any) -> dict[str, int]:
    """
    Concilia 1:1 facturas procesadas (`MATCH`/`MISSING_RECIPIENT`) pendientes de fusión
    contra cargos bancarios reales (`amount < 0`, `is_removed=False`, `invoice_match__isnull=True`).
    """
    invoices = list(
        Invoice.objects.filter(
            restaurant=restaurant,
            status=Invoice.Status.PROCESSED,
            is_merged=False,
            tax_match_status__in=[
                Invoice.TaxMatchStatus.MATCH,
                Invoice.TaxMatchStatus.MISSING_RECIPIENT,
            ],
            total_amount__gt=Decimal("0.00"),
        ).order_by("date", "created_at")
    )
    transactions = list(
        BankTransaction.objects.filter(
            connection__restaurant=restaurant,
            amount__lt=Decimal("0.00"),
            is_removed=False,
            invoice_match__isnull=True,
        ).order_by("date", "id")
    )

    if not invoices or not transactions:
        return {
            "reconciled": 0,
            "checked_invoices": len(invoices),
            "checked_transactions": len(transactions),
        }

    candidates: list[tuple[float, Decimal, int, Invoice, BankTransaction]] = []
    for inv in invoices:
        inv_total = inv.total_amount or Decimal("0.00")
        tolerance = max(
            Decimal("0.50"),
            (inv_total * Decimal("0.01")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        )
        inv_date = inv.date or inv.created_at.date()
        window_start = inv_date - timedelta(days=5)
        window_end = (inv.due_date or inv_date) + timedelta(days=45)

        for tx in transactions:
            if not (window_start <= tx.date <= window_end):
                continue
            amount_diff = abs(abs(tx.amount) - inv_total)
            if amount_diff > tolerance:
                continue
            sim = _supplier_similarity(inv.supplier, tx)
            if sim < 0.55:
                continue
            date_diff = abs((tx.date - inv_date).days)
            candidates.append((-sim, amount_diff, date_diff, inv, tx))

    candidates.sort(key=lambda row: (row[0], row[1], row[2], str(row[3].pk), row[4].pk))

    matched_invoices: set[Any] = set()
    matched_txs: set[int] = set()
    reconciled = 0

    for _neg_sim, _amt_diff, _date_diff, inv, tx in candidates:
        if inv.pk in matched_invoices or tx.pk in matched_txs:
            continue
        with transaction.atomic():
            locked_inv = (
                Invoice.objects.select_for_update()
                .filter(
                    pk=inv.pk,
                    restaurant=restaurant,
                    is_merged=False,
                    status=Invoice.Status.PROCESSED,
                )
                .first()
            )
            locked_tx = (
                BankTransaction.objects.select_for_update()
                .filter(
                    pk=tx.pk,
                    connection__restaurant=restaurant,
                    invoice_match__isnull=True,
                    is_removed=False,
                )
                .first()
            )
            if locked_inv is None or locked_tx is None:
                continue
            locked_tx.invoice_match = locked_inv
            locked_tx.save(update_fields=["invoice_match"])
            locked_inv.is_merged = True
            locked_inv.save(update_fields=["is_merged"])
            matched_invoices.add(inv.pk)
            matched_txs.add(tx.pk)
            reconciled += 1

    return {
        "reconciled": reconciled,
        "checked_invoices": len(invoices),
        "checked_transactions": len(transactions),
    }


def check_price_spikes(invoice: Invoice) -> None:
    """
    Heurística dinámica de detección de inflación/subidas de precios en `InvoiceLineItem`.
    Calcula la media móvil de los últimos 90 días por producto normalizado (y mismo proveedor
    si tiene histórico suficiente, con fallback al restaurante), sin palabras clave hardcodeadas.
    Excluye facturas `MISMATCH` y cuantifica el impacto mensual estimado en euros.
    """
    if invoice.tax_match_status == Invoice.TaxMatchStatus.MISMATCH:
        return

    ref_date = invoice.date or (
        invoice.created_at.date() if getattr(invoice, "created_at", None) else timezone.localdate()
    )
    cutoff_90d = ref_date - timedelta(days=90)
    cutoff_30d = ref_date - timedelta(days=30)

    raw_threshold = getattr(settings, "AI_PRICE_SPIKE_THRESHOLD_PCT", Decimal("15"))
    threshold_pct = Decimal(str(raw_threshold))
    spike_multiplier = Decimal("1.00") + (threshold_pct / Decimal("100"))

    hist_items = list(
        InvoiceLineItem.objects.select_related("invoice")
        .filter(
            invoice__restaurant=invoice.restaurant,
            invoice__status=Invoice.Status.PROCESSED,
            unit_price__gt=Decimal("0"),
        )
        .filter(
            Q(invoice__date__gte=cutoff_90d, invoice__date__lte=ref_date)
            | Q(
                invoice__date__isnull=True,
                invoice__created_at__date__gte=cutoff_90d,
                invoice__created_at__date__lte=ref_date,
            )
        )
        .exclude(invoice_id=invoice.id)
        .exclude(invoice__tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
    )

    by_prod_unit: dict[tuple[str, str], list[InvoiceLineItem]] = {}
    for hist in hist_items:
        key = (_normalize_product_name(hist.product_name), _normalize_unit(hist.unit))
        by_prod_unit.setdefault(key, []).append(hist)

    norm_inv_supplier = _normalize_supplier_text(invoice.supplier or "")

    for item in invoice.line_items.all():
        if not item.unit_price or item.unit_price <= Decimal("0"):
            continue
        product_name = (item.product_name or "").strip()
        if not product_name:
            continue

        norm_prod = _normalize_product_name(product_name)
        norm_unit = _normalize_unit(item.unit)
        candidates = by_prod_unit.get((norm_prod, norm_unit), [])
        if not candidates:
            continue

        selected_hist = candidates
        if norm_inv_supplier:
            same_supplier = [
                h
                for h in candidates
                if _normalize_supplier_text(h.invoice.supplier or "") == norm_inv_supplier
            ]
            if len(same_supplier) >= 2 or (
                len(same_supplier) >= 1 and len(candidates) == len(same_supplier)
            ):
                selected_hist = same_supplier

        hist_avg_raw = sum((h.unit_price for h in selected_hist), Decimal("0")) / Decimal(
            len(selected_hist)
        )
        hist_avg = hist_avg_raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if hist_avg <= Decimal("0"):
            continue

        current_price = Decimal(str(item.unit_price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        is_extreme = current_price >= hist_avg * Decimal("1.50")
        is_standard = len(selected_hist) >= 2 and current_price >= hist_avg * spike_multiplier
        if not (is_extreme or is_standard):
            continue

        spike_pct = (((current_price - hist_avg) / hist_avg) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        if is_extreme:
            severity = Alert.Severity.CRITICAL
        elif current_price >= hist_avg * Decimal("1.25"):
            severity = Alert.Severity.HIGH
        else:
            severity = Alert.Severity.MEDIUM

        delta_unit = current_price - hist_avg
        current_qty = Decimal(str(item.quantity or Decimal("1.0")))
        qty_30d = current_qty + sum(
            (
                h.quantity
                for h in selected_hist
                if (h.invoice.date or h.invoice.created_at.date()) >= cutoff_30d
            ),
            Decimal("0"),
        )
        if qty_30d <= current_qty and len(selected_hist) > 0:
            avg_90d_monthly = (
                sum((h.quantity for h in selected_hist), Decimal("0")) + current_qty
            ) / Decimal("3")
            monthly_qty = max(current_qty, avg_90d_monthly)
        else:
            monthly_qty = max(current_qty, qty_30d)
        monthly_impact = (delta_unit * monthly_qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        _create_alert_and_notify(
            restaurant=invoice.restaurant,
            invoice=invoice,
            alert_type=Alert.AlertType.PRICE_SPIKE,
            severity=severity,
            title=f"Subida de precio en {product_name} (+{spike_pct}%)",
            description=(
                f"📈 Subida de Precio (+{spike_pct}%): {product_name} a {current_price}€/{item.unit or 'ud'} "
                f"(Media histórica 90d: {hist_avg}€). Impacto mensual estimado: {monthly_impact} €/mes. "
                "Considera renegociar con el proveedor."
            ),
        )


def check_fraud(invoice):
    """
    Heuristic: Fraud Detection.
    1. Check for suspicious round amounts (e.g., exactly 500.00) without line items.
    2. Check for manual uploads at unusual hours (Night shifts).
    """
    if not invoice.total_amount:
        return

    # 1. Round Amount Check (>= 100 and multiple of 50 without detailed line items)
    has_items = invoice.line_items.exists() if hasattr(invoice, "line_items") else False
    if invoice.total_amount >= 100 and invoice.total_amount % 50 == 0 and not has_items:
        severity = (
            Alert.Severity.CRITICAL
            if invoice.total_amount >= Decimal("1000.00")
            else Alert.Severity.MEDIUM
        )
        _create_alert_and_notify(
            restaurant=invoice.restaurant,
            invoice=invoice,
            alert_type=Alert.AlertType.FRAUD_DETECTED,
            severity=severity,
            description=(
                f"🚩 Importe Sospechoso: La factura tiene un importe exactamente redondo "
                f"({invoice.total_amount}€) sin desglose de partidas ni líneas. "
                "Esto suele indicar falta de desglose real o estimaciones manuales."
            ),
        )

    # 2. Unusual Hour Check (Manual upload between 1 AM and 6 AM local time)
    if hasattr(invoice, "created_at") and invoice.created_at:
        local_created_at = (
            timezone.localtime(invoice.created_at)
            if timezone.is_aware(invoice.created_at)
            else invoice.created_at
        )
        upload_hour = local_created_at.hour
        if invoice.source == Invoice.Source.MANUAL and 1 <= upload_hour <= 5:
            _create_alert_and_notify(
                restaurant=invoice.restaurant,
                invoice=invoice,
                alert_type=Alert.AlertType.FRAUD_DETECTED,
                severity=Alert.Severity.LOW,
                description=(
                    f"🌙 Actividad Nocturna: Factura subida manualmente a las {upload_hour}:00 AM. "
                    "Verifica si corresponde a una entrega real o error administrativo."
                ),
            )


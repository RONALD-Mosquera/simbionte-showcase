"""
finance/serializers.py
----------------------
"""
import io
import math
import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from rest_framework import serializers

from ai_core.services.cfo_tools import normalize_actor_role
from .models import (
    BankTransaction,
    FiscalConfig,
    Invoice,
    InvoiceLineItem,
    InventoryItem,
    LaborCost,
    ManualCashBalance,
    ManualZClose,
    MonthlyFinancialBaseline,
    Recipe,
    RecipeIngredient,
    StaffingConfig,
    StaffShift,
    WasteLog,
)

class InvoiceLineItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLineItem
        fields = ["id", "product_name", "quantity", "unit", "unit_price", "total_price"]

class InvoiceSerializer(serializers.ModelSerializer):
    line_items = InvoiceLineItemSerializer(many=True, read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id", "supplier", "supplier_tax_id", "invoice_number",
            "date", "due_date", "subtotal_amount", "tax_amount",
            "total_amount", "currency", "status", "source", "line_items",
            "ocr_confidence_score", "ocr_error_code", "ocr_error_detail", "is_merged",
            "created_at", "updated_at"
        ]
        read_only_fields = [
            "id", "status", "source", "ocr_confidence_score",
            "ocr_error_code", "ocr_error_detail", "is_merged", "created_at", "updated_at",
        ]

class InvoiceUploadSerializer(serializers.Serializer):
    """Serializador para subir facturas (PDF o Imágenes)."""
    ALLOWED_EXTENSIONS = [".pdf", ".jpg", ".jpeg", ".png", ".webp"]
    MAX_FILE_SIZE = 15 * 1024 * 1024  # 15 MB
    _MAGIC_PREFIXES: dict[str, tuple[bytes, ...]] = {
        ".pdf": (b"%PDF-",),
        ".jpg": (b"\xff\xd8\xff",),
        ".jpeg": (b"\xff\xd8\xff",),
        ".png": (b"\x89PNG\r\n\x1a\n",),
    }

    file = serializers.FileField(
        required=True,
        help_text="Archivo de la factura (PDF, JPG o PNG)"
    )
    supplier = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        help_text="Nombre del proveedor (Opcional, la IA lo intentará extraer si no se envía)"
    )

    @classmethod
    def _has_valid_magic_bytes(cls, ext: str, header: bytes) -> bool:
        if ext == ".webp":
            return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
        prefixes = cls._MAGIC_PREFIXES.get(ext)
        if not prefixes:
            return False
        return any(header.startswith(prefix) for prefix in prefixes)

    def validate_file(self, value):
        import os
        if value.size > self.MAX_FILE_SIZE:
            raise serializers.ValidationError("El archivo supera el tamaño máximo permitido de 15 MB.")
        ext = os.path.splitext(value.name)[1].lower()
        if ext not in self.ALLOWED_EXTENSIONS:
            raise serializers.ValidationError(
                f"Formato '{ext}' no soportado. Extensiones permitidas: {', '.join(self.ALLOWED_EXTENSIONS)}"
            )

        try:
            if hasattr(value, "seek"):
                value.seek(0)
            header = value.read(16) or b""
        finally:
            if hasattr(value, "seek"):
                value.seek(0)

        if not self._has_valid_magic_bytes(ext, header):
            raise serializers.ValidationError(
                f"El contenido binario del archivo no corresponde con la extensión '{ext}'."
            )

        if ext == ".pdf":
            max_pages = max(1, int(getattr(settings, "MAX_PDF_PAGES", 10) or 10))
            strict_pdf = bool(getattr(settings, "STRICT_PDF_STRUCTURE", True))
            raw_pdf = b""
            try:
                if hasattr(value, "seek"):
                    value.seek(0)
                raw_pdf = value.read()
                reader = PdfReader(io.BytesIO(raw_pdf))
                if reader.is_encrypted:
                    raise serializers.ValidationError(
                        "El PDF está protegido o cifrado con contraseña. Desbloquéalo antes de subirlo."
                    )
                num_pages = len(reader.pages)
                if num_pages < 1:
                    raise serializers.ValidationError(
                        "El PDF no contiene páginas procesables."
                    )
                if num_pages > max_pages:
                    raise serializers.ValidationError(
                        f"El PDF tiene {num_pages} páginas y supera el máximo permitido de {max_pages} páginas por documento. "
                        "Divide el archivo antes de subirlo."
                    )
            except serializers.ValidationError:
                raise
            except (PdfReadError, Exception) as exc:
                if strict_pdf or b"%%EOF" in raw_pdf:
                    raise serializers.ValidationError(
                        "El archivo PDF está dañado, truncado o no se puede leer. Vuelve a exportarlo o súbelo como imagen."
                    ) from exc
            finally:
                if hasattr(value, "seek"):
                    value.seek(0)

        return value

class InventoryItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryItem
        fields = [
            "id", "name", "sku", "category", "unit", "current_stock",
            "min_stock_alert", "standard_cost", "total_waste", "created_at", "updated_at"
        ]
        read_only_fields = ["id", "total_waste", "created_at", "updated_at"]

class LaborCostSerializer(serializers.ModelSerializer):
    labor_cost_ratio = serializers.FloatField(read_only=True)
    is_within_target_margin = serializers.BooleanField(read_only=True)
    total_labor_cost = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = LaborCost
        fields = [
            "id", "period_type", "period_start", "period_end", "labor_category",
            "employee_name", "gross_salary", "social_security_cost", "other_costs",
            "total_revenue_period", "notes", "labor_cost_ratio", "is_within_target_margin",
            "total_labor_cost", "created_at", "updated_at"
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

# ---------------------------------------------------------------------------
# BankTransaction — Movimientos bancarios
# ---------------------------------------------------------------------------

class BankTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = BankTransaction
        fields = [
            "id", "plaid_transaction_id", "date", "amount", "currency",
            "name", "merchant_name", "category", "pending", "created_at"
        ]
        read_only_fields = ["id", "created_at"]


class MonthlyFinancialBaselineSerializer(serializers.ModelSerializer):
    total_labor_cost = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    total_opex_cost = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    total_taxes_cost = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    effective_cogs = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    food_cost_ratio = serializers.DecimalField(max_digits=7, decimal_places=2, read_only=True)
    labor_cost_ratio = serializers.DecimalField(max_digits=7, decimal_places=2, read_only=True)
    prime_cost_ratio = serializers.DecimalField(max_digits=7, decimal_places=2, read_only=True)
    gross_margin_pct = serializers.DecimalField(max_digits=7, decimal_places=2, read_only=True)
    break_even_monthly = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    break_even_daily = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    net_operating_estimate = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = MonthlyFinancialBaseline
        fields = [
            "id",
            "period_year",
            "period_month",
            "data_trust_tier",
            "is_fiscal_auditable",
            "status",
            "source",
            "is_deleted",
            "currency",
            "confirmed_at",
            "created_at",
            "updated_at",
            # Ingresos
            "total_sales",
            "sales_sala",
            "sales_delivery",
            "sales_other",
            "iva_repercutido",
            # COGS
            "fb_purchases",
            "food_purchases",
            "beverage_purchases",
            "inventory_variation",
            "estimated_waste",
            # Labor
            "labor_gross_salaries",
            "labor_kitchen_cost",
            "labor_sala_cost",
            "labor_management_cost",
            "labor_social_security",
            "labor_other_costs",
            # OPEX
            "fixed_rent_costs",
            "electricity_cost",
            "gas_water_cost",
            "tpv_delivery_commissions",
            "advisory_software_cost",
            "insurance_maintenance_cost",
            "other_fixed_costs",
            # AEAT
            "tax_obligations",
            "tax_mod_303",
            "tax_mod_111",
            "tax_mod_115",
            "tax_mod_130_202",
            # Tesorería / Operativa
            "loan_debt_payments",
            "closing_bank_balance",
            "opening_days",
            # Propiedades calculadas
            "total_labor_cost",
            "total_opex_cost",
            "total_taxes_cost",
            "effective_cogs",
            "food_cost_ratio",
            "labor_cost_ratio",
            "prime_cost_ratio",
            "gross_margin_pct",
            "break_even_monthly",
            "break_even_daily",
            "net_operating_estimate",
        ]
        read_only_fields = [
            "id",
            "data_trust_tier",
            "is_fiscal_auditable",
            "confirmed_at",
            "created_at",
            "updated_at",
        ]


class QuickEstimateInputSerializer(serializers.Serializer):
    avg_monthly_sales = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.01"),
        max_value=Decimal("9999999999.99"),
    )
    staff_count = serializers.IntegerField(min_value=0, max_value=500)


_HOUR_KEY_RE = re.compile(r"^([01]\d|2[0-3]):00$")


class StaffingConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffingConfig
        fields = [
            "opening_time",
            "closing_time",
            "target_sales_per_staff_hour",
            "hourly_sales_estimates",
            "updated_at",
        ]
        read_only_fields = ["updated_at"]

    def validate_target_sales_per_staff_hour(self, value: Decimal) -> Decimal:
        if value < Decimal("1.00"):
            raise serializers.ValidationError("El objetivo venta/hora debe ser al menos 1.00 €.")
        return value

    def validate_hourly_sales_estimates(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("hourly_sales_estimates debe ser un diccionario {'HH:00': valor}.")
        cleaned: dict[str, float] = {}
        for key, raw_val in value.items():
            key_str = str(key).strip()
            if not _HOUR_KEY_RE.match(key_str):
                raise serializers.ValidationError(
                    f"Clave horaria inválida '{key_str}'. Formato esperado: 'HH:00' (00:00 a 23:00)."
                )
            if isinstance(raw_val, bool):
                raise serializers.ValidationError(f"Valor inválido para '{key_str}'.")
            try:
                num = float(raw_val)
            except (TypeError, ValueError) as err:
                raise serializers.ValidationError(f"Valor numérico inválido para '{key_str}'.") from err
            if not math.isfinite(num) or num < 0 or num > 1_000_000:
                raise serializers.ValidationError(
                    f"El valor para '{key_str}' debe estar entre 0 y 1.000.000."
                )
            cleaned[key_str] = round(num, 2)
        return cleaned

    def validate(self, attrs):
        opening = attrs.get("opening_time", getattr(self.instance, "opening_time", None))
        closing = attrs.get("closing_time", getattr(self.instance, "closing_time", None))
        if opening is not None and closing is not None and opening == closing:
            raise serializers.ValidationError(
                {"closing_time": "La hora de cierre no puede ser igual a la hora de apertura."}
            )
        return attrs


class StaffShiftSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffShift
        fields = [
            "id",
            "staff_label",
            "role",
            "hourly_cost",
            "start_time",
            "end_time",
            "second_start_time",
            "second_end_time",
            "day_of_week",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_staff_label(self, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("El nombre o puesto del empleado no puede estar vacío.")
        return cleaned

    def validate_hourly_cost(self, value: Decimal) -> Decimal:
        if value < Decimal("0.00"):
            raise serializers.ValidationError("El coste por hora no puede ser negativo.")
        return value

    def validate_day_of_week(self, value):
        if value is not None and not (0 <= value <= 6):
            raise serializers.ValidationError("day_of_week debe ser nulo o estar entre 0 (Lunes) y 6 (Domingo).")
        return value

    def validate(self, attrs):
        start = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end = attrs.get("end_time", getattr(self.instance, "end_time", None))
        if start is not None and end is not None and start == end:
            raise serializers.ValidationError(
                {"end_time": "La hora de fin no puede coincidir con la de inicio."}
            )

        s2_start = attrs.get("second_start_time", getattr(self.instance, "second_start_time", None))
        s2_end = attrs.get("second_end_time", getattr(self.instance, "second_end_time", None))
        if (s2_start is None) != (s2_end is None):
            raise serializers.ValidationError(
                {"second_end_time": "Debes indicar tanto inicio como fin para el segundo tramo."}
            )
        if s2_start is not None and s2_end is not None and s2_start == s2_end:
            raise serializers.ValidationError(
                {"second_end_time": "El inicio y fin del segundo tramo no pueden ser iguales."}
            )
        return attrs

    def to_representation(self, instance: StaffShift) -> dict[str, Any]:
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None) if request is not None else None
        role = normalize_actor_role(getattr(user, "role", None))
        if request is None or role not in {"OWNER", "ADMIN_SIMBIONTE"}:
            data["hourly_cost"] = None
        return data


class ApplyShiftOptimizationSerializer(serializers.Serializer):
    start_time = serializers.TimeField(required=False)
    end_time = serializers.TimeField(required=False)

    def validate(self, attrs):
        has_start = "start_time" in attrs
        has_end = "end_time" in attrs
        if has_start != has_end:
            raise serializers.ValidationError("Debes enviar tanto start_time como end_time.")
        if has_start and attrs["start_time"] == attrs["end_time"]:
            raise serializers.ValidationError("start_time y end_time no pueden ser iguales.")
        return attrs


class FiscalConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = FiscalConfig
        fields = [
            "irpf_rate",
            "iva_rate",
            "monthly_social_security",
            "is_configured",
            "updated_at",
        ]
        read_only_fields = ["is_configured", "updated_at"]

    def validate_irpf_rate(self, value: Decimal) -> Decimal:
        if value < Decimal("0.00") or value > Decimal("60.00"):
            raise serializers.ValidationError("El tipo de IRPF debe estar entre 0% y 60%.")
        return value

    def validate_iva_rate(self, value: Decimal) -> Decimal:
        if value < Decimal("0.00") or value > Decimal("30.00"):
            raise serializers.ValidationError("El IVA promedio debe estar entre 0% y 30%.")
        return value

    def validate_monthly_social_security(self, value: Decimal) -> Decimal:
        if value < Decimal("0.00"):
            raise serializers.ValidationError("La Seguridad Social mensual no puede ser negativa.")
        return value

    def to_representation(self, instance: FiscalConfig) -> dict[str, object]:
        data = super().to_representation(instance)
        return {
            "irpf_rate": float(instance.irpf_rate),
            "iva_rate": float(instance.iva_rate),
            "monthly_social_security": float(instance.monthly_social_security),
            "is_configured": instance.is_configured,
            "updated_at": data.get("updated_at"),
        }


# ---------------------------------------------------------------------------
# Escandallos (Recipe / RecipeIngredient) y Mermas (WasteLog)
# ---------------------------------------------------------------------------

class RecipeIngredientInputSerializer(serializers.Serializer):
    inventory_item_id = serializers.IntegerField(min_value=1)
    gross_quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=4,
        min_value=Decimal("0.0001"),
        required=False,
    )
    net_quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=4,
        min_value=Decimal("0.0001"),
        required=False,
    )
    waste_pct = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0.00"),
        max_value=Decimal("99.00"),
        required=False,
        default=Decimal("0.00"),
    )
    unit = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        restaurant = self.context.get("restaurant")
        item_id = attrs["inventory_item_id"]
        inv_item = (
            InventoryItem.objects.filter(pk=item_id, restaurant=restaurant).first()
            if restaurant is not None
            else None
        )
        if inv_item is None:
            raise serializers.ValidationError(
                {"inventory_item_id": "El ítem de inventario no existe en tu restaurante."}
            )
        attrs["inventory_item"] = inv_item

        gross_qty = attrs.get("gross_quantity")
        net_qty = attrs.get("net_quantity")
        if gross_qty is None and net_qty is None:
            raise serializers.ValidationError(
                "Debes indicar al menos 'gross_quantity' o 'net_quantity' para cada ingrediente."
            )

        waste_pct = attrs.get("waste_pct", Decimal("0.00"))
        divisor = Decimal("1.00") - (waste_pct / Decimal("100"))
        if gross_qty is None and net_qty is not None:
            gross_qty = (net_qty / divisor).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        elif net_qty is None and gross_qty is not None:
            net_qty = (gross_qty * divisor).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

        attrs["gross_quantity"] = gross_qty
        attrs["net_quantity"] = net_qty
        attrs["waste_pct"] = waste_pct
        attrs["unit"] = (attrs.get("unit") or inv_item.unit or "kg").strip()[:20] or "kg"
        return attrs


class RecipeCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    category = serializers.CharField(max_length=100, required=False, default="General")
    sale_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    pos_product_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(required=False, default=True)
    ingredients = RecipeIngredientInputSerializer(many=True)

    def validate_ingredients(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not value:
            raise serializers.ValidationError("Debes incluir al menos un ingrediente.")
        return value

    def validate_name(self, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("El nombre del escandallo no puede estar vacío.")
        restaurant = self.context.get("restaurant")
        if restaurant is not None and Recipe.objects.filter(restaurant=restaurant, name__iexact=cleaned).exists():
            raise serializers.ValidationError("Ya existe un escandallo con este nombre en tu restaurante.")
        return cleaned

    def validate_category(self, value: str) -> str:
        cleaned = (value or "").strip()
        return cleaned[:100] or "General"

    def create(self, validated_data):
        restaurant = self.context["restaurant"]
        ingredients_data = validated_data.pop("ingredients")
        with transaction.atomic():
            recipe = Recipe.objects.create(
                restaurant=restaurant,
                name=validated_data["name"],
                category=validated_data.get("category", "General"),
                sale_price=validated_data["sale_price"],
                pos_product_name=(validated_data.get("pos_product_name") or "").strip()[:255],
                is_active=validated_data.get("is_active", True),
            )
            for ing in ingredients_data:
                RecipeIngredient.objects.create(
                    recipe=recipe,
                    inventory_item=ing["inventory_item"],
                    gross_quantity=ing["gross_quantity"],
                    net_quantity=ing["net_quantity"],
                    waste_pct=ing["waste_pct"],
                    unit=ing["unit"],
                )
        return recipe


class RecipeIngredientDetailSerializer(serializers.ModelSerializer):
    inventory_item_id = serializers.IntegerField(read_only=True)
    inventory_item_name = serializers.CharField(source="inventory_item.name", read_only=True)
    unit_cost = serializers.SerializerMethodField()
    ingredient_cost = serializers.SerializerMethodField()

    class Meta:
        model = RecipeIngredient
        fields = [
            "id",
            "inventory_item_id",
            "inventory_item_name",
            "gross_quantity",
            "net_quantity",
            "waste_pct",
            "unit",
            "unit_cost",
            "ingredient_cost",
        ]

    def get_unit_cost(self, obj: RecipeIngredient) -> float:
        return float(obj.inventory_item.standard_cost or Decimal("0.00"))

    def get_ingredient_cost(self, obj: RecipeIngredient) -> float:
        return float(obj.ingredient_cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class RecipeDetailSerializer(serializers.ModelSerializer):
    ingredients = RecipeIngredientDetailSerializer(many=True, read_only=True)
    food_cost = serializers.SerializerMethodField()
    price = serializers.SerializerMethodField()
    margin = serializers.SerializerMethodField()
    food_cost_pct = serializers.SerializerMethodField()

    class Meta:
        model = Recipe
        fields = [
            "id",
            "name",
            "category",
            "price",
            "food_cost",
            "margin",
            "food_cost_pct",
            "pos_product_name",
            "is_active",
            "ingredients",
            "created_at",
            "updated_at",
        ]

    def get_food_cost(self, obj: Recipe) -> float:
        return float(obj.theoretical_food_cost)

    def get_price(self, obj: Recipe) -> float:
        return float(obj.sale_price)

    def get_margin(self, obj: Recipe) -> float:
        return float(obj.gross_margin)

    def get_food_cost_pct(self, obj: Recipe) -> float:
        return float(obj.food_cost_pct)


class WasteLogCreateSerializer(serializers.Serializer):
    inventory_item_id = serializers.IntegerField(min_value=1)
    date = serializers.DateField(required=False)
    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )
    reason = serializers.ChoiceField(choices=WasteLog.Reason.choices)
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)

    def validate_inventory_item_id(self, value: int) -> int:
        restaurant = self.context.get("restaurant")
        if restaurant is None or not InventoryItem.objects.filter(pk=value, restaurant=restaurant).exists():
            raise serializers.ValidationError("El ítem de inventario no existe en tu restaurante.")
        return value

    def validate(self, attrs):
        if attrs.get("date") is None:
            attrs["date"] = timezone.localdate()
        return attrs


class WasteLogSerializer(serializers.ModelSerializer):
    inventory_item_id = serializers.IntegerField(read_only=True)
    inventory_item_name = serializers.CharField(source="inventory_item.name", read_only=True)
    inventory_item_unit = serializers.CharField(source="inventory_item.unit", read_only=True)
    inventory_item_current_stock = serializers.SerializerMethodField()
    inventory_item_total_waste = serializers.SerializerMethodField()
    reason_display = serializers.CharField(source="get_reason_display", read_only=True)
    quantity = serializers.SerializerMethodField()
    estimated_cost = serializers.SerializerMethodField()

    class Meta:
        model = WasteLog
        fields = [
            "id",
            "inventory_item_id",
            "inventory_item_name",
            "inventory_item_unit",
            "inventory_item_current_stock",
            "inventory_item_total_waste",
            "date",
            "quantity",
            "reason",
            "reason_display",
            "notes",
            "estimated_cost",
            "created_at",
        ]

    def get_quantity(self, obj: WasteLog) -> float:
        return float(obj.quantity)

    def get_estimated_cost(self, obj: WasteLog) -> float:
        return float(obj.estimated_cost)

    def get_inventory_item_current_stock(self, obj: WasteLog) -> float:
        return float(obj.inventory_item.current_stock)

    def get_inventory_item_total_waste(self, obj: WasteLog) -> float:
        return float(obj.inventory_item.total_waste)


_ZERO_MONEY = Decimal("0.00")


class ManualZCloseSerializer(serializers.ModelSerializer):
    """Serializador read/create para Cierre Z manual (deslinde Anti-HERMES)."""

    close_date = serializers.DateField(required=False)
    cash_amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=_ZERO_MONEY, default=_ZERO_MONEY
    )
    card_amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=_ZERO_MONEY, default=_ZERO_MONEY
    )
    transfer_amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=_ZERO_MONEY, default=_ZERO_MONEY
    )
    other_expenses = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=_ZERO_MONEY, default=_ZERO_MONEY, required=False
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)

    class Meta:
        model = ManualZClose
        fields = [
            "id",
            "close_date",
            "cash_amount",
            "card_amount",
            "transfer_amount",
            "other_expenses",
            "total_sales",
            "notes",
            "source",
            "is_fiscal_auditable",
            "created_at",
        ]
        read_only_fields = ["id", "total_sales", "source", "is_fiscal_auditable", "created_at"]

    def validate(self, attrs):
        if attrs.get("close_date") is None:
            attrs["close_date"] = timezone.localdate()
        cash = attrs.get("cash_amount", _ZERO_MONEY)
        card = attrs.get("card_amount", _ZERO_MONEY)
        transfer = attrs.get("transfer_amount", _ZERO_MONEY)
        expenses = attrs.get("other_expenses", _ZERO_MONEY)
        if (cash + card + transfer) <= _ZERO_MONEY and expenses <= _ZERO_MONEY:
            raise serializers.ValidationError(
                "Introduce al menos un importe mayor que 0,00 € para registrar el Cierre Z."
            )
        return attrs


class ManualCashBalanceSerializer(serializers.ModelSerializer):
    """Serializador read/create para Saldo manual de tesorería (deslinde Anti-HERMES)."""

    recorded_at = serializers.DateTimeField(required=False)
    cash_balance = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=_ZERO_MONEY, default=_ZERO_MONEY
    )
    bank_balance = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=_ZERO_MONEY, default=_ZERO_MONEY
    )
    crypto_balance = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=_ZERO_MONEY, default=_ZERO_MONEY, required=False
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)

    class Meta:
        model = ManualCashBalance
        fields = [
            "id",
            "recorded_at",
            "cash_balance",
            "bank_balance",
            "crypto_balance",
            "total_balance",
            "notes",
            "source",
            "is_fiscal_auditable",
            "created_at",
        ]
        read_only_fields = ["id", "total_balance", "source", "is_fiscal_auditable", "created_at"]

    def validate(self, attrs):
        if attrs.get("recorded_at") is None:
            attrs["recorded_at"] = timezone.now()
        return attrs





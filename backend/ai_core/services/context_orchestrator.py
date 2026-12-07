"""
ai_core/services/context_orchestrator.py
----------------------------------------
Orquestador de Contexto Omnisciente (``BusinessContextOrchestrator``):
  - ``DataAvailabilityManifest``: conteo rápido por tenant para saber qué canales
    tienen datos reales antes de invocar al LLM.
  - Enrutador de Intención Multi-Dominio: combina múltiples dominios en una sola
    consulta (ej. turnos + ventas TPV + fiscalidad + escandallos + bancos).
  - Abstención Determinista (0 Tokens, 0 Alucinación): cortocircuita sin llamar al
    LLM cuando se pregunta por un dominio específico sin datos o bloqueado por RBAC,
    devolviendo ``missing_data_cta`` accionable.
  - ``PIIScrubber`` (GDPR): seudonimiza nombres de empleados, DNIs/NIEs e IBANs en
    memoria antes de enviar al LLM y rehidrata nombres únicamente al ``OWNER``.
  - Sanitización Anti-Indirect Prompt Injection via ``sanitize_untrusted_for_prompt``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from .cfo_tools import CFOToolRegistry, filter_alerts_for_role, normalize_actor_role
from .prompt_builder import (
    TAG_ALERTS_QUOTA,
    TAG_BANK_CASHFLOW,
    TAG_FISCAL_SHIELD,
    TAG_HISTORICAL_BASELINE,
    TAG_INVENTORY_RECIPES,
    TAG_INVOICES,
    TAG_KPI_SUMMARY,
    TAG_POS_SALES,
    TAG_STAFF_SCHEDULE,
    TenantProfile,
    sanitize_untrusted_for_prompt,
    wrap_xml,
)
from .rag_service import RestaurantRAGService, TenantIsolationError
from .token_budget import ContextSection

logger = logging.getLogger("ai_core.orchestrator")


# ---------------------------------------------------------------------------
# Manifiesto de Disponibilidad de Datos por Tenant
# ---------------------------------------------------------------------------

@dataclass
class DataAvailabilityManifest:
    """Conteo rápido de registros reales por canal para un restaurante."""

    restaurant_id: int
    invoices_count: int = 0
    pos_sales_count: int = 0
    shifts_count: int = 0
    labor_costs_count: int = 0
    bank_tx_count: int = 0
    bank_connections_count: int = 0
    fiscal_configured: bool = False
    alerts_count: int = 0
    baseline_months_count: int = 0
    inventory_count: int = 0
    recipes_count: int = 0
    waste_logs_count: int = 0

    @classmethod
    def for_restaurant(
        cls,
        restaurant: Any,
        actor_role: str = "OWNER",
    ) -> DataAvailabilityManifest:
        from finance.models import (
            Alert,
            BankConnection,
            BankTransaction,
            FiscalConfig,
            InventoryItem,
            Invoice,
            LaborCost,
            MonthlyFinancialBaseline,
            Recipe,
            StaffShift,
            WasteLog,
        )
        from pos_integrations.services import UnifiedPOSQueryService

        if restaurant is None or not getattr(restaurant, "pk", None):
            raise TenantIsolationError("Restaurant inválido para construir DataAvailabilityManifest.")

        role = normalize_actor_role(actor_role)
        sr_qs, receipts_qs = UnifiedPOSQueryService._get_scoped_querysets(restaurant)
        pos_sales_count = sr_qs.count() + receipts_qs.count()

        invoices_count = (
            Invoice.objects.filter(
                restaurant=restaurant, status=Invoice.Status.PROCESSED
            )
            .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
            .count()
        )
        shifts_count = StaffShift.objects.filter(restaurant=restaurant, is_active=True).count()
        alerts_qs = filter_alerts_for_role(
            Alert.objects.filter(restaurant=restaurant, is_dismissed=False),
            role,
        )
        alerts_count = alerts_qs.count()

        baseline_months_count = MonthlyFinancialBaseline.objects.filter(
            restaurant=restaurant,
            status=MonthlyFinancialBaseline.Status.CONFIRMED,
            is_deleted=False,
        ).count()
        inventory_count = InventoryItem.objects.filter(restaurant=restaurant).count()
        recipes_count = Recipe.objects.filter(restaurant=restaurant, is_active=True).count()
        waste_logs_count = WasteLog.objects.filter(restaurant=restaurant).count()

        if role == "STAFF":
            labor_costs_count = 0
            bank_tx_count = 0
            bank_connections_count = 0
            fiscal_configured = False
        else:
            labor_costs_count = LaborCost.objects.filter(restaurant=restaurant).count()
            bank_tx_count = BankTransaction.objects.filter(
                connection__restaurant=restaurant,
                is_removed=False,
            ).count()
            bank_connections_count = BankConnection.objects.filter(
                restaurant=restaurant, is_active=True
            ).count()
            fiscal_configured = FiscalConfig.objects.filter(
                restaurant=restaurant, is_configured=True
            ).exists()

        return cls(
            restaurant_id=int(restaurant.pk),
            invoices_count=invoices_count,
            pos_sales_count=pos_sales_count,
            shifts_count=shifts_count,
            labor_costs_count=labor_costs_count,
            bank_tx_count=bank_tx_count,
            bank_connections_count=bank_connections_count,
            fiscal_configured=fiscal_configured,
            alerts_count=alerts_count,
            baseline_months_count=baseline_months_count,
            inventory_count=inventory_count,
            recipes_count=recipes_count,
            waste_logs_count=waste_logs_count,
        )

    def domain_has_data(self, domain: str) -> bool:
        if domain == "invoices":
            return self.invoices_count > 0
        if domain == "pos":
            return self.pos_sales_count > 0
        if domain == "staff":
            return self.shifts_count > 0 or self.labor_costs_count > 0
        if domain == "bank":
            return self.bank_tx_count > 0 or self.bank_connections_count > 0
        if domain == "fiscal":
            return (
                self.fiscal_configured
                or self.invoices_count > 0
                or self.pos_sales_count > 0
                or self.labor_costs_count > 0
                or self.alerts_count > 0
            )
        if domain == "inventory":
            return (
                self.inventory_count > 0
                or self.recipes_count > 0
                or self.waste_logs_count > 0
            )
        if domain == "baseline":
            return self.baseline_months_count > 0
        if domain == "quota":
            return True
        return True

    def available_domains(self) -> list[str]:
        ordered = ["invoices", "pos", "staff", "fiscal", "bank", "inventory", "baseline"]
        return [d for d in ordered if self.domain_has_data(d)]

    def as_dict(self) -> dict[str, Any]:
        return {
            "restaurant_id": self.restaurant_id,
            "invoices_count": self.invoices_count,
            "pos_sales_count": self.pos_sales_count,
            "shifts_count": self.shifts_count,
            "labor_costs_count": self.labor_costs_count,
            "bank_tx_count": self.bank_tx_count,
            "bank_connections_count": self.bank_connections_count,
            "fiscal_configured": self.fiscal_configured,
            "alerts_count": self.alerts_count,
            "baseline_months_count": self.baseline_months_count,
            "inventory_count": self.inventory_count,
            "recipes_count": self.recipes_count,
            "waste_logs_count": self.waste_logs_count,
        }


# ---------------------------------------------------------------------------
# PIIScrubber (GDPR)
# ---------------------------------------------------------------------------

_DNI_NIE_RE = re.compile(r"\b(?:[XYZ]\d{7}|\d{8})[A-HJ-NP-TV-Z]\b", re.IGNORECASE)
_IBAN_RE = re.compile(
    r"\b[A-Z]{2}\d{2}(?:[\s-]?[A-Z0-9]{4}){2,7}(?:[\s-]?[A-Z0-9]{1,4})?\b",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?<![\w#])(?:\+[1-9](?:[\s-]?\d){6,14}|[6789](?:[\s-]?\d){8})(?!\w)"
)
_EMPLOYEE_ROLE_STOPWORDS = frozenset({
    "sala",
    "cocina",
    "barra",
    "encargado",
    "delivery",
    "turno",
    "extra",
    "mañana",
    "tarde",
    "noche",
    "camarero",
    "camarera",
    "cocinero",
    "cocinera",
    "jefe",
    "ayudante",
    "mesa",
    "limpieza",
    "caja",
    "local",
    "cliente",
    "mar",
    "sol",
    "luz",
    "paz",
})


class PIIScrubber:
    """Seudonimiza PII (empleados, DNIs/NIEs, IBANs, emails, teléfonos) antes de enviar al LLM."""

    def __init__(self) -> None:
        self._employee_token_to_name: dict[str, str] = {}
        self._name_lower_to_token: dict[str, str] = {}
        self._emp_counter = 0
        self._dni_counter = 0
        self._iban_counter = 0
        self._email_counter = 0
        self._dni_map: dict[str, str] = {}
        self._iban_map: dict[str, str] = {}
        self._email_map: dict[str, str] = {}
        self._phone_map: dict[str, str] = {}

    def register_employee_names(self, names: Iterable[str]) -> None:
        for raw_name in names:
            clean = " ".join((raw_name or "").split()).strip()
            if not clean:
                continue
            key = clean.lower()
            if key in self._name_lower_to_token:
                token = self._name_lower_to_token[key]
            else:
                self._emp_counter += 1
                token = f"[EMPLEADO_{self._emp_counter:02d}]"
                self._name_lower_to_token[key] = token
                self._employee_token_to_name[token] = clean

            for part in re.split(r"[\s,;/()]+", clean):
                part_clean = part.strip(".-_'\"").lower()
                if (
                    len(part_clean) >= 4
                    and part_clean not in _EMPLOYEE_ROLE_STOPWORDS
                    and part_clean not in self._name_lower_to_token
                ):
                    self._name_lower_to_token[part_clean] = token

    def scrub(self, text: str) -> str:
        if not text:
            return ""
        result = text

        def _sub_dni(match: re.Match[str]) -> str:
            val = match.group(0)
            if val not in self._dni_map:
                self._dni_counter += 1
                self._dni_map[val] = f"[DNI_REDACTED_{self._dni_counter:02d}]"
            return self._dni_map[val]

        def _sub_iban(match: re.Match[str]) -> str:
            val = match.group(0)
            # Evitar falsos positivos cortos que no parezcan IBAN real (min 15 chars sin espacios)
            compact = val.replace(" ", "").replace("-", "")
            if len(compact) < 15:
                return val
            if val not in self._iban_map:
                self._iban_counter += 1
                self._iban_map[val] = f"[IBAN_REDACTED_{self._iban_counter:02d}]"
            return self._iban_map[val]

        def _sub_email(match: re.Match[str]) -> str:
            val = match.group(0)
            key = val.lower()
            if key not in self._email_map:
                self._email_counter += 1
                self._email_map[key] = f"[EMAIL_REDACTED_{self._email_counter:02d}]"
            return self._email_map[key]

        def _sub_phone(match: re.Match[str]) -> str:
            val = match.group(0)
            if val not in self._phone_map:
                self._phone_map[val] = f"[PHONE_REDACTED_{len(self._phone_map) + 1:02d}]"
            return self._phone_map[val]

        # Redactar primero PII estructurado (emails, IBAN, DNI/NIE, teléfonos) para no filtrar dominios
        result = _EMAIL_RE.sub(_sub_email, result)
        result = _DNI_NIE_RE.sub(_sub_dni, result)
        result = _IBAN_RE.sub(_sub_iban, result)
        result = _PHONE_RE.sub(_sub_phone, result)

        # Reemplazar nombres registrados (de mayor longitud a menor para evitar colisiones parciales)
        for name_lower in sorted(self._name_lower_to_token, key=len, reverse=True):
            token = self._name_lower_to_token[name_lower]
            pattern = re.compile(rf"(?<!\w){re.escape(name_lower)}(?!\w)", re.IGNORECASE)
            result = pattern.sub(token, result)

        return result

    def rehydrate(self, text: str, actor_role: str = "OWNER") -> str:
        """Restaura nombres de empleados solo para ``OWNER`` / ``ADMIN_SIMBIONTE``.

        Para ``STAFF``, jamás se rehidratan nombres/PII ni DNIs/IBANs.
        """
        if not text:
            return ""
        role = normalize_actor_role(actor_role)
        if role == "STAFF":
            return text
        result = text
        for token, real_name in self._employee_token_to_name.items():
            result = result.replace(token, real_name)
        return result


# ---------------------------------------------------------------------------
# Enrutador de Intención y Abstención Determinista
# ---------------------------------------------------------------------------

_DOMAIN_PATTERNS: dict[str, re.Pattern[str]] = {
    "bank": re.compile(
        r"\b(?:banco|bancos|bancari[oa]s?|tesorer[ií]a|saldo\s+bancario|movimientos?\s+bancarios?|"
        r"plaid|cuenta\s+corriente|pagos?\s+hu[eé]rfanos?|conciliaci[oó]n\s+bancaria|liquidez)\b",
        re.IGNORECASE,
    ),
    "fiscal": re.compile(
        r"\b(?:iva|irpf|hacienda|aeat|impuestos?|modelo\s*303|fiscal(?:idad)?|tribut\w*|"
        r"anti-?hermes|deuda\s+fiscal|hucha\s+aeat|alertas?\s+fiscales?)\b",
        re.IGNORECASE,
    ),
    "staff": re.compile(
        r"\b(?:turno|turnos|horario|horarios|cuadrante|cuadrantes|personal|plantilla|"
        r"empleados?|productividad|eficiencia\s+horaria)\b",
        re.IGNORECASE,
    ),
    "invoices": re.compile(
        r"\b(?:facturas?|albar[aá]n|albaranes|proveedores?|subida\s+de\s+precios?|"
        r"perros?\s+dormidos?|precio\s+unitario)\b",
        re.IGNORECASE,
    ),
    "pos": re.compile(
        r"\b(?:tpv|pos|tickets?|ventas?\s+(?:tpv|del\s+d[ií]a|diarias?|de\s+hoy|por\s+hora)|"
        r"arqueo|poster|[aá]gora|redsys|square|franja\s+horaria|ticket\s+medio|anulaci[oó]n(?:es)?)\b",
        re.IGNORECASE,
    ),
    "inventory": re.compile(
        r"\b(?:inventario|stock|escandallos?|recetas?|mermas?|desperdicio|bcg|"
        r"platos?\s+estrella|platos?\s+perro|food\s+cost\s+te[oó]rico)\b",
        re.IGNORECASE,
    ),
    "baseline": re.compile(
        r"\b(?:baseline|hist[oó]rico\s+3\s*m(?:eses)?|tres\s+meses|break[- ]?even|"
        r"punto\s+de\s+equilibrio)\b",
        re.IGNORECASE,
    ),
}

_QUOTA_RE = re.compile(
    r"\b(?:cuota|fair\s+use|l[ií]mite\s+de\s+facturas|suscripci[oó]n|plan\s+activo)\b",
    re.IGNORECASE,
)

_STAFF_LABOR_SENSITIVE_RE = re.compile(
    r"\b(?:n[oó]mina|n[oó]minas|salario|salarios|sueldo|sueldos|seguridad\s+social|"
    r"coste\s+laboral|labor\s+cost)\b",
    re.IGNORECASE,
)
_ALERTS_RE = re.compile(r"\b(?:alertas?|nudges?)\b", re.IGNORECASE)

_DOMAIN_EMPTY_ABSTENTIONS: dict[str, dict[str, Any]] = {
    "invoices": {
        "message": (
            "Dato no registrado en tu cuenta: todavía no tienes facturas procesadas. "
            "Sube tu primera factura en el Escáner OCR para analizar proveedores y variaciones de precio."
        ),
        "cta": {"label": "Subir Primera Factura", "route": "/scanner"},
    },
    "pos": {
        "message": (
            "Dato no registrado en tu cuenta: aún no hay tickets de TPV sincronizados. "
            "Conecta tu TPV para analizar ventas, ticket medio y ranking de platos."
        ),
        "cta": {"label": "Conectar TPV / POS", "route": "/connect-tpv"},
    },
    "bank": {
        "message": (
            "Dato no registrado en tu cuenta: no tienes ninguna cuenta bancaria conectada ni movimientos PSD2. "
            "Vincula tu banco para auditar liquidez y pagos huérfanos."
        ),
        "cta": {"label": "Conectar Cuenta Bancaria", "route": "/connect-bank"},
    },
    "staff": {
        "message": (
            "Dato no registrado en tu cuenta: aún no has cargado turnos en Control de Horarios. "
            "Configura tus turnos o importa el cuadrante para calcular ahorros operativos."
        ),
        "cta": {"label": "Configurar Control de Horarios", "route": "/efficiency"},
    },
    "fiscal": {
        "message": (
            "Dato no registrado en tu cuenta: todavía no hay facturas, ventas TPV ni configuración fiscal "
            "suficiente para proyectar IVA/IRPF."
        ),
        "cta": {"label": "Configurar Escudo Fiscal", "route": "/finance"},
    },
    "inventory": {
        "message": (
            "Dato no registrado en tu cuenta: aún no tienes escandallos, inventario ni registros de merma. "
            "Crea tu primer escandallo para controlar el Food Cost teórico y la Matriz BCG."
        ),
        "cta": {"label": "Crear Escandallos e Inventario", "route": "/costs"},
    },
    "baseline": {
        "message": (
            "Dato no registrado en tu cuenta: no tienes meses confirmados en tu Baseline Histórico 3M. "
            "Completa el baseline para calcular tu punto de equilibrio histórico."
        ),
        "cta": {"label": "Cargar Baseline Histórico 3M", "route": "/finance/baseline"},
    },
}


@dataclass
class OrchestrationResult:
    """Salida preparada por ``BusinessContextOrchestrator`` para el LLM o abstención."""

    restaurant_id: int
    actor_role: str
    profile: TenantProfile
    sections: list[ContextSection] = field(default_factory=list)
    allowed_refs: set[tuple[str, str]] = field(default_factory=set)
    raw_shifts: list[dict[str, Any]] = field(default_factory=list)
    is_fiscal_auditable: bool = False
    scrubber: PIIScrubber = field(default_factory=PIIScrubber)
    abstained: bool = False
    abstention_message: str = ""
    abstention_action_type: str | None = None
    abstention_metadata: dict[str, Any] = field(default_factory=dict)
    selected_domains: list[str] = field(default_factory=list)


class BusinessContextOrchestrator:
    """Orquesta disponibilidad, RBAC, herramientas deterministas, PII scrubbing y XML."""

    def __init__(self, rag_service: RestaurantRAGService | None = None) -> None:
        self.rag = rag_service or RestaurantRAGService()

    @staticmethod
    def classify_intents(query: str) -> tuple[list[str], bool]:
        """Devuelve ``(dominios_especificos, es_pregunta_sensible_laboral)``."""
        text = query or ""
        matched: list[str] = []
        for domain, pattern in _DOMAIN_PATTERNS.items():
            if pattern.search(text):
                matched.append(domain)
        is_labor_sensitive = bool(_STAFF_LABOR_SENSITIVE_RE.search(text))
        if is_labor_sensitive and "staff" not in matched:
            matched.append("staff")
        if _ALERTS_RE.search(text) and "fiscal" not in matched:
            matched.append("fiscal")
        if _QUOTA_RE.search(text) and "quota" not in matched:
            matched.append("quota")
        return matched, is_labor_sensitive

    def orchestrate(
        self,
        *,
        restaurant_id: int,
        user_message: str,
        actor_role: str = "OWNER",
        strict_abstention: bool = True,
    ) -> OrchestrationResult:
        from users.models import Restaurant

        role = normalize_actor_role(actor_role)
        try:
            restaurant = Restaurant.objects.select_related("owner", "ai_config").get(pk=restaurant_id)
        except Restaurant.DoesNotExist as exc:
            raise TenantIsolationError(
                f"El restaurante {restaurant_id} no existe. No se recupera contexto sin tenant válido."
            ) from exc

        profile = self.rag.get_tenant_profile(restaurant_id)
        explicit_domains, is_labor_sensitive = self.classify_intents(user_message)

        # 1. Compuerta RBAC antes de consultar datos sensibles si el rol es STAFF
        if role == "STAFF":
            is_tax_query = bool(_DOMAIN_PATTERNS["fiscal"].search(user_message or ""))
            if (
                "bank" in explicit_domains
                or "baseline" in explicit_domains
                or "quota" in explicit_domains
                or is_tax_query
                or is_labor_sensitive
            ):
                return OrchestrationResult(
                    restaurant_id=restaurant_id,
                    actor_role=role,
                    profile=profile,
                    abstained=True,
                    abstention_message=(
                        "Acceso restringido por política RBAC: el perfil STAFF no tiene permisos "
                        "para consultar saldos bancarios, nóminas, baseline financiero ni proyecciones fiscales del propietario."
                    ),
                    abstention_action_type="rbac_restricted",
                    abstention_metadata={"restricted": True, "reason": "STAFF_RBAC_RESTRICTED"},
                    selected_domains=explicit_domains,
                )

        # 2. Manifiesto de disponibilidad (<50ms con count())
        manifest = DataAvailabilityManifest.for_restaurant(restaurant, actor_role=role)

        # 3. Abstención determinista cuando se consulta un dominio específico vacío (0 tokens)
        if strict_abstention and explicit_domains:
            non_empty = [d for d in explicit_domains if manifest.domain_has_data(d)]
            if not non_empty:
                primary_empty = explicit_domains[0]
                spec = _DOMAIN_EMPTY_ABSTENTIONS.get(primary_empty)
                if spec is not None:
                    return OrchestrationResult(
                        restaurant_id=restaurant_id,
                        actor_role=role,
                        profile=profile,
                        abstained=True,
                        abstention_message=spec["message"],
                        abstention_action_type="missing_data_cta",
                        abstention_metadata={
                            "missing_domain": primary_empty,
                            "missing_data_cta": spec["cta"],
                            "availability": manifest.as_dict(),
                        },
                        selected_domains=explicit_domains,
                    )

        # 4. Selección multi-dominio para ejecución determinista
        if explicit_domains:
            domains_to_run = ["kpi"] + [
                d for d in explicit_domains if d not in {"kpi", "quota"}
            ]
        else:
            # Consulta general/estratégica: KPIs + todos los dominios con datos reales
            avail = manifest.available_domains()
            if role == "STAFF":
                avail = [d for d in avail if d not in {"bank", "baseline"}]
            domains_to_run = ["kpi"] + avail

        # Asegurar que si pregunta por baseline/cuota también se incluya baseline (solo no-STAFF)
        if (
            role != "STAFF"
            and "baseline" not in domains_to_run
            and ("quota" in explicit_domains or manifest.baseline_months_count > 0)
        ):
            domains_to_run.append("baseline")

        # 5. Ejecutar herramientas deterministas scoped al tenant
        exec_bundle = CFOToolRegistry.execute_domains(
            restaurant,
            domains_to_run,
            query=user_message,
            actor_role=role,
            explicit_domains=explicit_domains,
        )
        results = exec_bundle["results"]
        allowed_refs = exec_bundle["allowed_refs"]
        raw_shifts = exec_bundle["raw_shifts"]
        is_fiscal_auditable = bool(exec_bundle["is_fiscal_auditable"])

        # 6. Registrar siempre nombres de plantilla en PIIScrubber (cualquier dominio o historial)
        from finance.models import LaborCost, StaffShift

        scrubber = PIIScrubber()
        employee_names: list[str] = [
            str(label)
            for label in StaffShift.objects.filter(restaurant=restaurant).values_list(
                "staff_label", flat=True
            )
            if label
        ]
        if role != "STAFF":
            employee_names.extend(
                str(emp)
                for emp in LaborCost.objects.filter(restaurant=restaurant)
                .exclude(employee_name="")
                .values_list("employee_name", flat=True)
                if emp
            )
        staff_res = results.get("staff")
        if staff_res:
            for s in staff_res.get("shifts", []):
                if s.get("staff_label"):
                    employee_names.append(str(s["staff_label"]))
        scrubber.register_employee_names(employee_names)

        # 7. Renderizar secciones XML sanitizadas + scrubbed
        sections = self._render_sections(
            results=results,
            explicit_domains=explicit_domains,
            manifest=manifest,
            scrubber=scrubber,
            actor_role=role,
        )

        return OrchestrationResult(
            restaurant_id=restaurant_id,
            actor_role=role,
            profile=profile,
            sections=sections,
            allowed_refs=allowed_refs,
            raw_shifts=raw_shifts,
            is_fiscal_auditable=is_fiscal_auditable,
            scrubber=scrubber,
            abstained=False,
            selected_domains=domains_to_run,
        )

    # ------------------------------------------------------------------
    # Renderizado XML seguro
    # ------------------------------------------------------------------

    @staticmethod
    def _clean(value: Any, scrubber: PIIScrubber, max_len: int = 350) -> str:
        sanitized = sanitize_untrusted_for_prompt(value, max_length=max_len)
        return scrubber.scrub(sanitized)

    def _render_sections(
        self,
        *,
        results: dict[str, dict[str, Any]],
        explicit_domains: list[str],
        manifest: DataAvailabilityManifest,
        scrubber: PIIScrubber,
        actor_role: str,
    ) -> list[ContextSection]:
        sections: list[ContextSection] = []

        # Avisar explícitamente si algún sub-dominio de una consulta multi-dominio está vacío
        missing_notes = [
            f"DOMINIO SIN DATOS ({d}): 0 registros en BD. Declara su ausencia; no inventes cifras."
            for d in explicit_domains
            if not manifest.domain_has_data(d)
        ]

        if "kpi" in results:
            sections.append(self._render_kpi_section(results["kpi"], missing_notes))
        if "invoices" in results and results["invoices"].get("invoice_count", 0) > 0:
            sections.append(self._render_invoices_section(results["invoices"], scrubber))
        if "pos" in results and results["pos"].get("ticket_count", 0) > 0:
            sections.append(self._render_pos_section(results["pos"], scrubber))
        if "staff" in results and (
            results["staff"].get("shifts")
            or (
                not results["staff"].get("labor_cost", {}).get("restricted")
                and results["staff"].get("labor_cost", {}).get("records_count", 0) > 0
            )
        ):
            sections.append(self._render_staff_section(results["staff"], scrubber, actor_role))
        if "fiscal" in results:
            sec_fiscal, sec_alerts = self._render_fiscal_and_alerts_sections(
                results["fiscal"], scrubber
            )
            if sec_fiscal is not None:
                sections.append(sec_fiscal)
            if sec_alerts is not None:
                sections.append(sec_alerts)
        if "bank" in results and not results["bank"].get("restricted"):
            if results["bank"].get("total_transactions", 0) > 0 or results["bank"].get("connections"):
                sections.append(self._render_bank_section(results["bank"], scrubber))
        if "inventory" in results:
            inv_res = results["inventory"]
            if (
                inv_res.get("recipes_count", 0) > 0
                or inv_res.get("inventory_count", 0) > 0
                or inv_res.get("waste_logs_count", 0) > 0
            ):
                sections.append(self._render_inventory_section(inv_res, scrubber))
        if "baseline" in results:
            sec_base = self._render_baseline_section(results["baseline"], scrubber)
            if sec_base is not None:
                sections.append(sec_base)

        return sections

    def _render_kpi_section(
        self, data: dict[str, Any], missing_notes: list[str]
    ) -> ContextSection:
        m = data.get("metrics", {})
        avail = data.get("availability", {})
        avg_sales = m.get("avg_monthly_sales")
        avg_sales_str = f"{avg_sales} €" if avg_sales is not None else "N/D"
        pos_today = m.get("pos_sales_today")
        pos_today_str = f"{pos_today} €" if pos_today is not None else "N/D"
        cash_balance = m.get("cash_balance")
        cash_balance_str = f"{cash_balance} €" if cash_balance is not None else "N/D"
        lines = [
            f"data_origin={m.get('data_origin', 'NONE')} | is_fiscal_auditable={data.get('is_fiscal_auditable', False)}",
            f"Ventas mensuales medias: {avg_sales_str} | Ventas TPV hoy: {pos_today_str}",
            f"Food Cost: {m.get('food_cost', 'N/D')}% | Labor Cost: {m.get('labor_cost', 'N/D')}% | Prime Cost: {m.get('prime_cost', 'N/D')}% | Margen Bruto: {m.get('gross_margin', 'N/D')}%",
            f"Saldo caja bancaria: {cash_balance_str} | Health Score fiscal: {m.get('fiscal_health_score', 'N/D')}",
            (
                "Disponibilidad de canales: "
                f"facturas={avail.get('invoices_count', 0)}, tickets_tpv={avail.get('pos_sales_count', 0)}, "
                f"turnos={avail.get('shifts_count', 0)}, movimientos_banco={avail.get('bank_tx_count', 0)}, "
                f"escandallos={avail.get('recipes_count', 0)}, inventario={avail.get('inventory_count', 0)}, "
                f"mermas={avail.get('waste_logs_count', 0)}, baseline_3m={avail.get('baseline_months_count', 0)}"
            ),
        ]
        snap = data.get("latest_snapshot")
        if snap:
            lines.append(
                f"Último Snapshot ({snap['period']}): ingresos={snap['total_revenue']} €, "
                f"compras={snap['total_cost_of_goods']} €, personal={snap['total_labor_cost']} €, stale={snap['is_stale']}"
            )
        lines.extend(missing_notes)
        return ContextSection(
            name="kpi_summary",
            content=wrap_xml(TAG_KPI_SUMMARY, "\n".join(lines)),
            kind="dynamic",
            priority=5,
        )

    def _render_invoices_section(
        self, data: dict[str, Any], scrubber: PIIScrubber
    ) -> ContextSection:
        lines = [
            f"data_trust_tier=VERIFIED | Ventana {data['days']}d | Total facturas: {data['invoice_count']} | "
            f"Base: {data['total_subtotal']} € | IVA: {data['total_tax']} € | Total: {data['total_spend']} €"
        ]
        for sup in data.get("by_supplier", [])[:8]:
            s_name = self._clean(sup["supplier"], scrubber, 120)
            lines.append(
                f"- Proveedor {s_name} (CIF {self._clean(sup['supplier_tax_id'] or 'N/D', scrubber, 40)}): "
                f"{sup['invoice_count']} facturas, Base {sup['subtotal_amount']} €, Total {sup['total_amount']} €"
            )
        for pv in data.get("price_variations", [])[:8]:
            lines.append(
                f"- Variación precio {self._clean(pv['product_name'], scrubber, 120)} ({self._clean(pv['unit'], scrubber, 20)}) "
                f"[{self._clean(pv['supplier'], scrubber, 80)}]: {pv['first_price']} € [REF: {pv['first_ref']}] -> "
                f"{pv['last_price']} € [REF: {pv['last_ref']}] ({pv['delta_pct']}%)"
            )
        for inv in data.get("invoices", [])[:15]:
            sup_c = self._clean(inv["supplier"], scrubber, 120)
            num_c = self._clean(inv["invoice_number"], scrubber, 60)
            lines.append(
                f"- [{inv['date']}] {sup_c} · Factura {num_c} · Base {inv['subtotal_amount']} € · "
                f"IVA {inv['tax_amount']} € · Total {inv['total_amount']} € [REF: {inv['ref']}]"
            )
            for li in inv.get("line_items", [])[:5]:
                p_name = self._clean(li["product_name"], scrubber, 100)
                u_name = self._clean(li["unit"], scrubber, 20)
                lines.append(
                    f"    · {p_name}: {li['quantity']} {u_name} x {li['unit_price']} € = {li['total_price']} €"
                )
        return ContextSection(
            name="relevant_invoices",
            content=wrap_xml(TAG_INVOICES, "\n".join(lines)),
            kind="dynamic",
            priority=15,
        )

    def _render_pos_section(
        self, data: dict[str, Any], scrubber: PIIScrubber
    ) -> ContextSection:
        lines = [
            f"data_trust_tier=VERIFIED | Ventana {data['days']}d | Tickets: {data['ticket_count']} | "
            f"Ventas Brutas: {data['gross_total']} € | Netas: {data['net_total']} € | IVA: {data['tax_total']} € | "
            f"Ticket Medio Bruto: {data['avg_ticket_gross']} € (Neto: {data['avg_ticket_net']} €)"
        ]
        if data.get("truncated"):
            lines.append(
                "Nota: el desglose horario y ranking de productos se muestran sobre los 5.000 "
                "tickets más recientes por fuente; los totales globales cubren toda la ventana."
            )
        if data.get("hourly_breakdown"):
            franjas = ", ".join(
                f"{h['hour']} ({h['tickets']} tkts, {h['net_total']} € neto)"
                for h in data["hourly_breakdown"][:12]
            )
            lines.append(f"Franjas horarias: {franjas}")
        if data.get("top_products"):
            lines.append("Top productos vendidos:")
            for p in data["top_products"][:10]:
                lines.append(
                    f"  · {self._clean(p['product_name'], scrubber, 100)}: {p['quantity']} uds, {p['revenue']} €"
                )
        for t in data.get("recent_tickets", [])[:12]:
            lines.append(
                f"- [{t['timestamp']}] {self._clean(t['provider'], scrubber, 30)} "
                f"#{self._clean(t['ticket_number'], scrubber, 50)} · Total {t['total']} € "
                f"(Neto {t['net_total']} €) [REF: {t['ref']}]"
            )
        return ContextSection(
            name="relevant_pos_sales",
            content=wrap_xml(TAG_POS_SALES, "\n".join(lines)),
            kind="dynamic",
            priority=20,
        )

    def _render_staff_section(
        self, data: dict[str, Any], scrubber: PIIScrubber, actor_role: str
    ) -> ContextSection:
        kpis = data.get("kpis", {})
        is_staff = actor_role == "STAFF"
        header = (
            f"data_trust_tier=VERIFIED | Turnos activos: {kpis.get('active_shifts_count', 0)} | "
            f"Eficiencia global: {kpis.get('global_efficiency_pct', 0)}%"
        )
        if not is_staff:
            header += (
                f" | Ahorro potencial total: {data.get('total_potential_saving_eur', '0.00')} €"
            )
        header += f" | Hora sobredimensionada pico: {kpis.get('overstaffed_peak_hour') or 'ninguna'}"
        lines = [header]
        for s in data.get("shifts", [])[:25]:
            emp_label = self._clean(s["staff_label"], scrubber, 100)
            saving_part = "" if is_staff else f" | ahorro {s['saving_eur']} €"
            lines.append(
                f"- {emp_label} ({self._clean(s['role'], scrubber, 30)}): "
                f"actual {s['original']} -> optimizado {s['optimized_hours_label']}"
                f"{saving_part} | estado={s['status']} [REF: {s['ref']}]"
            )
        labor = data.get("labor_cost", {})
        if not is_staff and not labor.get("restricted") and labor.get("records_count", 0) > 0:
            lines.append(
                f"Coste laboral real (LaborCost): Bruto {labor['total_gross_salary']} € + "
                f"SS {labor['total_social_security']} € + Otros {labor['total_other_costs']} € = "
                f"Total {labor['total_labor_cost']} € | Ratio laboral: {labor.get('labor_cost_ratio_pct') or 'N/D'}%"
            )
        return ContextSection(
            name="staff_schedule",
            content=wrap_xml(TAG_STAFF_SCHEDULE, "\n".join(lines)),
            kind="dynamic",
            priority=25,
        )

    def _render_fiscal_and_alerts_sections(
        self, data: dict[str, Any], scrubber: PIIScrubber
    ) -> tuple[ContextSection | None, ContextSection | None]:
        sec_fiscal = None
        if not data.get("restricted"):
            proj = data.get("fiscal_projection", {})
            cfg = proj.get("config", {})
            month = proj.get("month", {})
            quarter = proj.get("quarter", {})
            lines = [
                f"data_trust_tier=VERIFIED (Anti-HERMES estricto, sin mezcla de baseline) | "
                f"Config IRPF={cfg.get('irpf_rate', 15)}% · IVA={cfg.get('iva_rate', 21)}% · "
                f"SS mensual={cfg.get('monthly_social_security', 0)} €",
                f"Mes en curso: Deuda AEAT={month.get('total_deuda', 0)} € (IVA cobrado {month.get('iva_cobrado', 0)} € - "
                f"IVA pagado {month.get('iva_pagado', 0)} € = IVA neto {month.get('iva_neto', 0)} € | "
                f"IRPF {month.get('irpf', 0)} € | SS {month.get('seg_social', 0)} €)",
                f"Trimestre en curso (Modelo 303): Deuda AEAT={quarter.get('total_deuda', 0)} € "
                f"(IVA neto {quarter.get('iva_neto', 0)} € | IRPF {quarter.get('irpf', 0)} € | "
                f"SS {quarter.get('seg_social', 0)} € | Ventas netas {quarter.get('ventas_netas', 0)} €)",
            ]
            sec_fiscal = ContextSection(
                name="fiscal_shield",
                content=wrap_xml(TAG_FISCAL_SHIELD, "\n".join(lines)),
                kind="dynamic",
                priority=30,
            )

        alerts = data.get("alerts", [])
        sec_alerts = None
        if alerts:
            a_lines = ["Alertas activas:"]
            for a in alerts[:15]:
                title_c = self._clean(a["title"], scrubber, 120)
                desc_c = self._clean(a["description"], scrubber, 220)
                a_lines.append(
                    f"- [{a['severity']}] {title_c}: {desc_c} [REF: {a['ref']}]"
                )
            sec_alerts = ContextSection(
                name="alerts_section",
                content=wrap_xml(TAG_ALERTS_QUOTA, "\n".join(a_lines)),
                kind="dynamic",
                priority=35,
            )

        return sec_fiscal, sec_alerts

    def _render_bank_section(
        self, data: dict[str, Any], scrubber: PIIScrubber
    ) -> ContextSection:
        lines = [
            f"data_trust_tier=VERIFIED (Open Banking PSD2, >0 ingreso / <0 cargo) | "
            f"Saldo neto cuentas activas: {data['net_balance']} € | "
            f"Flujo {data['days']}d: ingresos {data['period_inflows']} €, salidas {data['period_outflows']} €, "
            f"neto {data['period_net_flow']} € | Pagos huérfanos sin factura: {data['orphan_payments_count']}"
        ]
        if data.get("orphan_payments"):
            lines.append("Pagos huérfanos recientes:")
            for op in data["orphan_payments"][:10]:
                merch = self._clean(op["merchant_name"], scrubber, 120)
                lines.append(
                    f"  · [{op['date']}] {merch}: {op['amount']} € [REF: {op['ref']}]"
                )
        for tx in data.get("recent_transactions", [])[:12]:
            merch = self._clean(tx["merchant_name"], scrubber, 120)
            lines.append(
                f"- [{tx['date']}] {merch} ({tx['direction']}): {tx['amount']} € "
                f"[REF: {tx['ref']}]"
            )
        return ContextSection(
            name="bank_cashflow",
            content=wrap_xml(TAG_BANK_CASHFLOW, "\n".join(lines)),
            kind="dynamic",
            priority=40,
        )

    def _render_inventory_section(
        self, data: dict[str, Any], scrubber: PIIScrubber
    ) -> ContextSection:
        fc = data.get("food_cost_metric", {})
        ws = data.get("waste_summary", {})
        lines = [
            f"data_trust_tier=VERIFIED | Food Cost Global: {fc.get('value', 0)}% ({fc.get('period', '')}) | "
            f"Escandallos activos: {data.get('recipes_count', 0)} | Materias primas: {data.get('inventory_count', 0)} | "
            f"Mermas 30d: {ws.get('total_cost_eur', 0)} € ({ws.get('entries_count', 0)} registros)"
        ]
        for r in data.get("recipes", [])[:15]:
            lines.append(
                f"- Plato {self._clean(r['name'], scrubber, 100)} (BCG={r['bcg_category']}): "
                f"PVP {r['sale_price']} € | Coste teórico {r['theoretical_food_cost']} € ({r['food_cost_pct']}%) | "
                f"Margen {r['gross_margin']} € | Ventas 30d {r['sales_volume']} uds [REF: {r['ref']}]"
            )
        for item in data.get("low_stock_items", [])[:10]:
            lines.append(
                f"- Stock bajo {self._clean(item['name'], scrubber, 100)}: {item['current_stock']} {self._clean(item['unit'], scrubber, 20)} "
                f"(mínimo {item['min_stock_alert']}) [REF: {item['ref']}]"
            )
        for wl in data.get("waste_logs", [])[:10]:
            lines.append(
                f"- Merma [{wl['date']}] {self._clean(wl['item_name'], scrubber, 100)}: "
                f"{wl['quantity']} {self._clean(wl['unit'], scrubber, 20)} ({wl['reason']}) = {wl['estimated_cost']} € [REF: {wl['ref']}]"
            )
        return ContextSection(
            name="inventory_and_recipes",
            content=wrap_xml(TAG_INVENTORY_RECIPES, "\n".join(lines)),
            kind="dynamic",
            priority=45,
        )

    def _render_baseline_section(
        self, data: dict[str, Any], scrubber: PIIScrubber
    ) -> ContextSection | None:
        if data.get("restricted"):
            return None
        baselines = data.get("baselines", [])
        quota = data.get("quota", {})
        lines: list[str] = []
        if baselines:
            s3m = data.get("summary_3m", {})
            lines.append(
                "origen=SELF_DECLARED_BASELINE (is_fiscal_auditable=false, NO mezclar con datos fiscales AEAT/VERIFIED) · "
                f"Media mensual ventas: {s3m.get('avg_monthly_sales', 0)} € | "
                f"Food cost {s3m.get('food_cost_ratio', 0)}% | Labor {s3m.get('labor_cost_ratio', 0)}% | "
                f"Break-even diario {s3m.get('break_even_daily', 0)} €"
            )
            for b in baselines:
                lines.append(
                    f"- [{b['period']}] Fuente {self._clean(b['source'], scrubber, 40)} · "
                    f"Ventas {b['total_sales']} € · COGS {b['effective_cogs']} € ({b['food_cost_ratio']}%) · "
                    f"Personal {b['total_labor_cost']} € ({b['labor_cost_ratio']}%) · "
                    f"Prime {b['prime_cost_ratio']}% · Break-even/día {b['break_even_daily']} € [REF: {b['ref']}]"
                )
        if quota:
            lines.append(
                f"Cuota Fair Use: Plan {quota.get('plan')} · Usadas {quota.get('used')}/{quota.get('limit')} "
                f"(restantes: {quota.get('remaining')}, {quota.get('percent')}%)"
            )
        if not lines:
            return None
        return ContextSection(
            name="historical_baseline_3m",
            content=wrap_xml(TAG_HISTORICAL_BASELINE, "\n".join(lines)),
            kind="dynamic",
            priority=100,
        )


__all__ = [
    "BusinessContextOrchestrator",
    "DataAvailabilityManifest",
    "OrchestrationResult",
    "PIIScrubber",
    "sanitize_untrusted_for_prompt",
]

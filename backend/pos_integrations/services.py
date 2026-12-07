"""
pos_integrations/services.py
-----------------------------
Patrón Adaptador para la integración de múltiples TPVs (Ágora, Redsys, Square).

Arquitectura:
  - BasePOSClient: Interfaz abstracta que define el contrato de todos los clientes.
  - AgoraClient, RedsysClient, SquareClient: Implementaciones concretas que traducen
    el payload nativo de cada TPV al formato JSON estándar de Simbionte.
  - POSClientFactory: Instancia el cliente correcto según el provider_name.

Garantías de Robustez:
  - transaction.atomic(): Todas las escrituras masivas en BD se envuelven en
    transacciones atómicas. Si falla a mitad del batch, se hace Rollback total.
  - get_or_create(): Idempotencia a nivel de servicio, en sintonía con
    unique_together del modelo, para manejar duplicados de forma elegante.
  - Normalización de IVA: Cada adaptador es responsable de calcular y desglosar
    el IVA español (10%/21%/4%) si el TPV no lo entrega ya desglosado.

Feature Flag (USE_SANDBOX_MOCKS / USE_MOCK_POS_DATA):
  - Si settings.USE_SANDBOX_MOCKS is True (o USE_MOCK_POS_DATA is True): Los métodos
    de red devuelven datos de prueba locales sin hacer llamadas HTTP.
  - Si settings.USE_SANDBOX_MOCKS is False (default en producción): Se realizan
    llamadas HTTP reales a la API del TPV con:
    * timeout=10 segundos para no bloquear workers de Celery.
    * raise_for_status() para convertir errores 4xx/5xx en excepciones
      que activan el retry_backoff de Celery.
"""

import base64
import datetime
import hashlib
import hmac
import logging
import re
from abc import ABC, abstractmethod
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from utils.helpers import safe_decimal as _safe_decimal

logger = logging.getLogger(__name__)

# Timeout global para todas las llamadas HTTP a TPVs externos.
# Previene que un servidor TPV caído bloquee workers de Celery indefinidamente.
HTTP_TIMEOUT: int = 10


# ---------------------------------------------------------------------------
# Formato estándar de línea de ticket (contrato interno Simbionte)
# ---------------------------------------------------------------------------

def build_line_item(
    nombre: str,
    cantidad: int | float,
    precio_unitario: float,
    iva_percentage: int = 10,
) -> dict:
    """
    Construye una línea de ticket en el formato estándar de Simbionte.

    Calcula el tax_amount automáticamente si el TPV no lo entrega desglosado.
    El IVA por defecto en hostelería española es 10%.

    Args:
        nombre: Nombre del producto.
        cantidad: Unidades vendidas.
        precio_unitario: Precio SIN IVA por unidad.
        iva_percentage: Tipo de IVA (4, 10, 21). Default 10 (hostelería).

    Returns:
        dict con el formato estándar de Simbionte.
    """
    precio_unitario = float(precio_unitario)
    tax_amount = round(precio_unitario * cantidad * (iva_percentage / 100), 2)
    return {
        "nombre": nombre,
        "cantidad": float(cantidad),
        "precio_unitario": precio_unitario,
        "iva_percentage": iva_percentage,
        "tax_amount": tax_amount,
    }


# ---------------------------------------------------------------------------
# BasePOSClient — Interfaz abstracta (Contrato del Adaptador)
# ---------------------------------------------------------------------------

class BasePOSClient(ABC):
    """
    Clase base que define el contrato que todos los clientes POS deben cumplir.

    Cada implementación concreta traduce el lenguaje nativo del TPV al
    formato estándar de Simbionte, desacoplando el resto del sistema de
    la especificidad de cada proveedor.
    """

    def __init__(self, connection: Any) -> None:
        """
        Args:
            connection: Instancia de POSConnection con los tokens desencriptados.
        """
        self.connection = connection

    @abstractmethod
    def authenticate(self) -> bool:
        """
        Verifica que las credenciales almacenadas son válidas.

        Returns:
            True si la autenticación es exitosa.

        Raises:
            ConnectionError: Si las credenciales son inválidas o el TPV no responde.
        """
        ...

    @abstractmethod
    def fetch_daily_sales(self, date: Any = None) -> list[dict]:
        """
        Obtiene las ventas de un día específico desde el TPV.

        Args:
            date: Fecha a consultar. Si es None, usa la fecha actual.

        Returns:
            Lista de dicts en el formato estándar de Simbionte con 'line_items'.
        """
        ...

    @abstractmethod
    def normalize_webhook_payload(self, raw_payload: dict) -> dict | None:
        """
        Transforma el payload raw de un webhook al formato estándar de Simbionte.
        Valida la autenticidad del payload (HMAC) si el proveedor lo soporta.

        Args:
            raw_payload: El cuerpo JSON del webhook tal como lo envía el TPV.

        Returns:
            dict normalizado en formato Simbionte, o None si el payload es inválido.
        """
        ...

    @transaction.atomic
    def persist_sales(self, sales_data: list[dict], source: str = "SYNC") -> int:
        """
        Persiste un lote de ventas normalizadas en la BD de forma atómica.

        Utiliza get_or_create para garantizar idempotencia: si el ticket ya existe
        (ej. por reintento del TPV o re-sincronización), se ignora silenciosamente
        sin generar error.

        CRÍTICO: transaction.atomic() garantiza que si falla a mitad del batch
        (ej. error de BD al registro #47 de 100), se hace Rollback total.
        No quedan datos a medias en la BD.

        Args:
            sales_data: Lista de tickets normalizados en formato Simbionte.
            source: 'SYNC', 'WEBHOOK' o 'MANUAL'.

        Returns:
            Número de registros nuevos creados (no los duplicados ignorados).
        """
        # Importación local para evitar dependencias circulares en el módulo
        from .models import POSSaleRecord

        created_count = 0
        for sale in sales_data:
            try:
                _, created = POSSaleRecord.objects.get_or_create(
                    connection=self.connection,
                    ticket_number=sale["ticket_number"],
                    defaults={
                        "fecha":       sale.get("fecha", timezone.now()),
                        "total":       _safe_decimal(sale.get("total"), Decimal("0.00"), "total"),
                        "total_tax":   _safe_decimal(sale.get("total_tax"), Decimal("0.00"), "total_tax"),
                        "line_items":  sale.get("line_items", []),
                        "raw_payload": sale.get("raw_payload", {}),
                        "source":      source,
                    },
                )
                if created:
                    created_count += 1
                else:
                    logger.info(
                        "[POS] Ticket idempotente ignorado: %s (connection=%s)",
                        sale["ticket_number"],
                        self.connection.id,
                    )
            except Exception as exc:
                logger.error(
                    "[POS] Error al persistir ticket %s: %s",
                    sale.get("ticket_number", "?"), exc,
                )
                raise  # Re-raise para que transaction.atomic() haga Rollback

        logger.info(
            "[POS] Persistidos %d/%d tickets (connection=%s, source=%s)",
            created_count, len(sales_data), self.connection.id, source,
        )
        return created_count


# ---------------------------------------------------------------------------
# AgoraClient — Adaptador para Ágora TPV (hostelería española)
# ---------------------------------------------------------------------------

class AgoraClient(BasePOSClient):
    """
    Adaptador para Ágora TPV.

    Ágora es el TPV líder en hostelería española. Su API REST usa
    autenticación por API Key en el header y devuelve tickets con IVA ya
    desglosado por línea de producto.

    URL: Se lee desde self.connection.api_url (configurada por el cliente)
    ya que Ágora despliega instancias por cliente.

    Referencia de la API: https://developers.agorasoftware.com/
    """

    def _get_base_url(self) -> str:
        """
        Obtiene la URL base para las llamadas a la API de Ágora.
        Lee desde connection.api_url (URL específica del cliente).

        Raises:
            ConnectionError: Si api_url no está configurada.
        """
        api_url = getattr(self.connection, "api_url", None)
        if not api_url:
            raise ConnectionError(
                f"[Ágora] api_url no configurada para la conexión id={self.connection.id}. "
                "El cliente debe proporcionar la URL de su instalación de Ágora."
            )
        return api_url.rstrip("/")

    def _get_auth_headers(self) -> dict[str, str]:
        """Devuelve los headers de autenticación con la API Key desencriptada."""
        return {
            "Authorization": f"Api-Key {self.connection.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def authenticate(self) -> bool:
        """
        Verifica la API Key de Ágora contra su endpoint de autenticación.

        En modo MOCK: Devuelve True si la api_key no está vacía.
        En modo REAL: Hace GET a /auth/verify con la API Key y espera 200 OK.

        Returns:
            True si la autenticación es exitosa.

        Raises:
            ConnectionError: Si las credenciales son inválidas.
            requests.exceptions.RequestException: Si hay error de red o timeout.
        """
        if not self.connection.api_key:
            raise ConnectionError("Ágora: api_key no configurada.")

        if settings.USE_MOCK_POS_DATA:
            logger.info(
                "[Ágora] 🟡 MOCK: Autenticación simulada exitosa para connection=%s",
                self.connection.id,
            )
            return True

        # --- Llamada HTTP real ---
        base_url = self._get_base_url()
        url = f"{base_url}/auth/verify"
        logger.info("[Ágora] 🌐 REAL: Verificando API Key en %s", url)

        response = requests.get(
            url,
            headers=self._get_auth_headers(),
            timeout=HTTP_TIMEOUT,
            allow_redirects=False,
        )
        response.raise_for_status()  # Lanza HTTPError para 4xx/5xx → Celery retry
        logger.info(
            "[Ágora] Autenticación exitosa para connection=%s",
            self.connection.id,
        )
        return True

    def fetch_daily_sales(self, date: Any = None) -> list[dict]:
        """
        Obtiene el cierre de caja del día desde Ágora.

        En modo MOCK: Retorna datos de ejemplo con la estructura real de Ágora.
        En modo REAL: Hace GET a /sales con el parámetro de fecha.

        Args:
            date: datetime. Si es None, usa la fecha actual.

        Returns:
            Lista de tickets normalizados en formato Simbionte.
        """
        target_date = date or timezone.now()

        if settings.USE_MOCK_POS_DATA:
            logger.info(
                "[Ágora] 🟡 MOCK: Retornando ventas de ejemplo para date=%s",
                target_date.date(),
            )
            # Payload simulado fiel a la estructura real de Ágora
            mock_agora_response = [
                {
                    "id": f"AGORA-MOCK-{target_date.strftime('%Y%m%d')}-001",
                    "fecha": target_date.isoformat(),
                    "total_con_iva": 58.20,
                    "lineas": [
                        {"nombre": "Entrecot 300gr", "cantidad": 1, "pvp_sin_iva": 22.73, "iva": 10},
                        {"nombre": "Coca-Cola 33cl", "cantidad": 2, "pvp_sin_iva": 1.82, "iva": 10},
                        {"nombre": "Vino Rioja D.O.", "cantidad": 1, "pvp_sin_iva": 8.18, "iva": 10},
                    ],
                }
            ]
            return [self._normalize_agora_ticket(t) for t in mock_agora_response]

        # --- Llamada HTTP real ---
        base_url = self._get_base_url()
        date_str = target_date.strftime("%Y-%m-%d")
        url = f"{base_url}/sales"
        logger.info("[Ágora] 🌐 REAL: Obteniendo ventas del día %s desde %s", date_str, url)

        response = requests.get(
            url,
            headers=self._get_auth_headers(),
            params={"fecha": date_str},
            timeout=HTTP_TIMEOUT,
            allow_redirects=False,
        )
        response.raise_for_status()  # HTTPError → Celery retry

        raw_tickets: list[dict] = response.json()
        logger.info(
            "[Ágora] Recibidos %d tickets del día %s (connection=%s)",
            len(raw_tickets), date_str, self.connection.id,
        )
        return [self._normalize_agora_ticket(t) for t in raw_tickets]

    def normalize_webhook_payload(self, raw_payload: dict) -> dict | None:
        """Normaliza un webhook de Ágora al formato estándar Simbionte."""
        if not raw_payload.get("id"):
            logger.warning("[Ágora] Webhook inválido: falta 'id'.")
            return None
        return self._normalize_agora_ticket(raw_payload)

    def _normalize_agora_ticket(self, agora_ticket: dict) -> dict:
        """
        Traduce el payload nativo de Ágora al formato estándar Simbionte.
        Calcula total_tax sumando los tax_amount de cada línea.
        """
        line_items = []
        for linea in agora_ticket.get("lineas", []):
            item = build_line_item(
                nombre=linea["nombre"],
                cantidad=linea["cantidad"],
                precio_unitario=linea["pvp_sin_iva"],
                iva_percentage=linea.get("iva", 10),
            )
            line_items.append(item)

        total_tax = round(sum(i["tax_amount"] for i in line_items), 2)

        return {
            "ticket_number": str(agora_ticket["id"]),
            "fecha":         agora_ticket.get("fecha", timezone.now().isoformat()),
            "total":         float(agora_ticket.get("total_con_iva", 0)),
            "total_tax":     total_tax,
            "line_items":    line_items,
            "raw_payload":   agora_ticket,
        }


# ---------------------------------------------------------------------------
# RedsysClient — Adaptador para Redsys / Servired (pasarela de pago)
# ---------------------------------------------------------------------------

class RedsysClient(BasePOSClient):
    """
    Adaptador para Redsys (red española de medios de pago).

    Redsys es la pasarela bancaria más usada en España. Opera por webhooks
    firmados (Ds_Signature) y no expone API de consulta de histórico.
    Su payload agrupa todos los productos en un único campo de descripción.
    El histórico se importa via CSV desde el portal de Redsys.
    """

    def authenticate(self) -> bool:
        """Redsys no requiere autenticación activa; usa HMAC en cada llamada."""
        logger.info("[Redsys] Autenticación por HMAC (no polling activo).")
        return True

    def fetch_daily_sales(self, date: Any = None) -> list[dict]:
        """
        Redsys no expone API de consulta histórica directa.
        El histórico debe importarse via CSV descargado desde su portal.

        Returns:
            Lista vacía (no soportado por diseño de la pasarela).
        """
        logger.warning(
            "[Redsys] fetch_daily_sales no soportado. "
            "Redsys opera exclusivamente por webhooks. "
            "Para importar histórico, usa el portal de Redsys → Exportar CSV."
        )
        return []

    def normalize_webhook_payload(self, raw_payload: dict) -> dict | None:
        """
        Normaliza un webhook de Redsys. El pago llega como un campo total
        sin desglose de productos (Redsys es pasarela, no TPV de cocina).
        Se crea un line_item genérico con el total y el IVA estándar de hostelería.
        """
        order_id = raw_payload.get("Ds_Order") or raw_payload.get("ds_order")
        amount   = raw_payload.get("Ds_Amount") or raw_payload.get("ds_amount")

        if not order_id or amount is None:
            logger.warning("[Redsys] Webhook inválido: faltan Ds_Order o Ds_Amount.")
            return None

        # Redsys envía el importe en céntimos (ej. 5820 = 58.20€)
        try:
            total_con_iva = float(amount) / 100
        except (ValueError, TypeError):
            logger.error("[Redsys] Ds_Amount inválido: %s", amount)
            return None

        # Redsys no desglosa productos: creamos 1 línea genérica
        base_sin_iva = round(total_con_iva / 1.10, 2)  # IVA 10% hostelería
        line_items = [
            build_line_item(
                nombre="Venta Redsys (sin desglose de líneas)",
                cantidad=1,
                precio_unitario=base_sin_iva,
                iva_percentage=10,
            )
        ]
        total_tax = round(total_con_iva - base_sin_iva, 2)

        return {
            "ticket_number": str(order_id),
            "fecha":         timezone.now().isoformat(),
            "total":         total_con_iva,
            "total_tax":     total_tax,
            "line_items":    line_items,
            "raw_payload":   raw_payload,
        }

    def validate_hmac(self, raw_payload: dict, received_signature: str, secret_key: str) -> bool:
        """
        Valida la firma HMAC-SHA256 de un webhook de Redsys.
        Usa el parámetro Ds_MerchantParameters como mensaje.
        """
        if (
            not isinstance(raw_payload, dict)
            or not isinstance(received_signature, str)
            or not isinstance(secret_key, str)
        ):
            return False
        merchant_params = raw_payload.get("Ds_MerchantParameters")
        if (
            not isinstance(merchant_params, str)
            or not merchant_params
            or not secret_key
            or not received_signature
        ):
            return False
        expected = hmac.new(
            secret_key.encode("utf-8"),
            merchant_params.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, received_signature)


# ---------------------------------------------------------------------------
# SquareClient — Adaptador para Square (OAuth2 → Personal Access Token)
# ---------------------------------------------------------------------------

class SquareClient(BasePOSClient):
    """
    Adaptador para Square (TPV internacional con API REST completa).

    Square ofrece desglose completo de productos, OAuth2 y webhooks firmados.
    Su API retorna los importes en centavos de moneda.

    Autenticación: Personal Access Token vía Bearer (simplificación táctica v1).
    El flujo completo de OAuth2 con redirecciones y callbacks está pendiente
    para una fase independiente de desarrollo.

    API Reference: https://developer.squareup.com/reference/square
    """

    BASE_URL: str = "https://connect.squareup.com/v2"

    def _get_auth_headers(self) -> dict[str, str]:
        """Devuelve los headers de autenticación con el access_token desencriptado."""
        return {
            "Authorization": f"Bearer {self.connection.access_token}",
            "Content-Type": "application/json",
            "Square-Version": "2024-01-18",
        }

    def authenticate(self) -> bool:
        """
        Verifica el Personal Access Token de Square.

        En modo MOCK: Devuelve True si hay access_token.
        En modo REAL: Hace GET a /merchants con el Bearer token y espera 200 OK.

        Returns:
            True si la autenticación es exitosa.

        Raises:
            ConnectionError: Si access_token no está configurado.
            requests.exceptions.RequestException: Si hay error de red o timeout.
        """
        if not self.connection.access_token:
            raise ConnectionError("Square: access_token no configurado.")

        if settings.USE_MOCK_POS_DATA:
            logger.info(
                "[Square] 🟡 MOCK: Autenticación simulada OK para connection=%s",
                self.connection.id,
            )
            return True

        # --- Llamada HTTP real ---
        url = f"{self.BASE_URL}/merchants"
        logger.info("[Square] 🌐 REAL: Verificando Personal Access Token en %s", url)

        response = requests.get(
            url,
            headers=self._get_auth_headers(),
            timeout=HTTP_TIMEOUT,
            allow_redirects=False,
        )
        response.raise_for_status()  # 401 → ConnectionError → Celery retry

        merchant_data = response.json()
        merchants = merchant_data.get("merchant") if isinstance(merchant_data, dict) else None
        if not isinstance(merchants, list) or not merchants or not isinstance(merchants[0], dict):
            raise ConnectionError("Square: respuesta de /merchants vacía o inválida.")
        logger.info(
            "[Square] Token válido. Merchant: %s (connection=%s)",
            merchants[0].get("business_name", "?"),
            self.connection.id,
        )
        return True

    def fetch_daily_sales(self, date: Any = None) -> list[dict]:
        """
        Obtiene transacciones de Square del día dado.

        En modo MOCK: Retorna datos de ejemplo con la estructura real de Square.
        En modo REAL: Hace POST a /orders/search filtrando por fecha.

        Args:
            date: datetime. Si es None, usa la fecha actual.

        Returns:
            Lista de tickets normalizados en formato Simbionte.
        """
        target_date = date or timezone.now()

        if settings.USE_MOCK_POS_DATA:
            logger.info(
                "[Square] 🟡 MOCK: Retornando ventas de ejemplo para date=%s",
                target_date.date(),
            )
            mock_square_response = {
                "orders": [
                    {
                        "id": f"SQUARE-MOCK-{target_date.strftime('%Y%m%d')}-001",
                        "created_at": target_date.isoformat(),
                        "total_money": {"amount": 5820, "currency": "EUR"},
                        "total_tax_money": {"amount": 529, "currency": "EUR"},
                        "line_items": [
                            {
                                "name": "Burger Especial",
                                "quantity": "2",
                                "base_price_money": {"amount": 1500, "currency": "EUR"},
                                "applied_taxes": [{"percentage": "10"}],
                            },
                            {
                                "name": "Refresco",
                                "quantity": "2",
                                "base_price_money": {"amount": 250, "currency": "EUR"},
                                "applied_taxes": [{"percentage": "10"}],
                            },
                        ],
                    }
                ]
            }
            return [self._normalize_square_order(o) for o in mock_square_response.get("orders", [])]

        # --- Llamada HTTP real ---
        url = f"{self.BASE_URL}/orders/search"
        date_str = target_date.strftime("%Y-%m-%d")

        # Square requiere un rango de tiempo para filtrar pedidos
        start_of_day = f"{date_str}T00:00:00Z"
        end_of_day   = f"{date_str}T23:59:59Z"

        # merchant_id es el location_id en Square
        location_id = self.connection.merchant_id or ""
        if not location_id:
            logger.warning(
                "[Square] merchant_id (location_id) no configurado en connection=%s. "
                "La búsqueda podría retornar resultados vacíos.",
                self.connection.id,
            )

        payload = {
            "location_ids": [location_id] if location_id else [],
            "query": {
                "filter": {
                    "date_time_filter": {
                        "created_at": {
                            "start_at": start_of_day,
                            "end_at": end_of_day,
                        }
                    },
                    "state_filter": {"states": ["COMPLETED"]},
                }
            },
        }

        logger.info(
            "[Square] 🌐 REAL: Buscando pedidos del día %s (connection=%s)",
            date_str, self.connection.id,
        )

        response = requests.post(
            url,
            headers=self._get_auth_headers(),
            json=payload,
            timeout=HTTP_TIMEOUT,
            allow_redirects=False,
        )
        response.raise_for_status()  # HTTPError → Celery retry

        orders = response.json().get("orders", [])
        logger.info(
            "[Square] Recibidos %d pedidos del día %s (connection=%s)",
            len(orders), date_str, self.connection.id,
        )
        return [self._normalize_square_order(o) for o in orders]

    def validate_hmac(
        self,
        notification_url: str,
        raw_body: bytes,
        received_signature: str,
        secret_key: str,
    ) -> bool:
        """
        Valida la firma HMAC-SHA256 Base64 de Square sobre (notification_url + raw_body).
        """
        if not secret_key or not received_signature:
            return False
        payload = notification_url.encode("utf-8") + raw_body
        digest = hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).digest()
        expected = base64.b64encode(digest).decode("utf-8")
        return hmac.compare_digest(expected, received_signature)

    def normalize_webhook_payload(self, raw_payload: dict) -> dict | None:
        """Normaliza un webhook de Square (evento order.updated o payment.created)."""
        data_obj = (raw_payload.get("data") or {}) if isinstance(raw_payload, dict) else {}
        obj = (data_obj.get("object") or {}) if isinstance(data_obj, dict) else {}
        order = obj.get("order") if isinstance(obj, dict) else None
        if not isinstance(order, dict) or not order:
            logger.warning("[Square] Webhook sin 'order' en data.object.")
            return None
        return self._normalize_square_order(order)

    def _normalize_square_order(self, order: dict) -> dict:
        """Traduce una orden de Square al formato estándar Simbionte."""
        line_items = []
        for item in (order.get("line_items") or []):
            if not isinstance(item, dict):
                continue
            iva = 10  # Default hostelería
            taxes = item.get("applied_taxes") or []
            if isinstance(taxes, list) and taxes and isinstance(taxes[0], dict) and taxes[0].get("percentage"):
                iva = int(float(taxes[0]["percentage"]))

            base_price_money = item.get("base_price_money") or {}
            precio_cents = (base_price_money.get("amount") if isinstance(base_price_money, dict) else 0) or 0
            precio_unitario = float(precio_cents) / 100  # Centavos → Euros

            try:
                cantidad = float(item.get("quantity") or 1)
            except (ValueError, TypeError):
                cantidad = 1.0

            line_items.append(build_line_item(
                nombre=item.get("name") or "Producto",
                cantidad=cantidad,
                precio_unitario=precio_unitario,
                iva_percentage=iva,
            ))

        total_money = order.get("total_money") or {}
        tax_money = order.get("total_tax_money") or {}
        total_cents   = (total_money.get("amount") if isinstance(total_money, dict) else 0) or 0
        tax_cents     = (tax_money.get("amount") if isinstance(tax_money, dict) else 0) or 0
        total_con_iva = float(total_cents) / 100
        total_tax     = float(tax_cents) / 100

        return {
            "ticket_number": str(order["id"]),
            "fecha":         order.get("created_at") or timezone.now().isoformat(),
            "total":         total_con_iva,
            "total_tax":     round(total_tax, 2),
            "line_items":    line_items,
            "raw_payload":   order,
        }


# ---------------------------------------------------------------------------
# PosterClient — Adaptador para Poster POS (OAuth2 + Webhooks)
# ---------------------------------------------------------------------------

_POSTER_ACCOUNT_NAME_RE = re.compile(r"^[a-zA-Z0-9-]{1,64}$")


class PosterClient(BasePOSClient):
    """
    Adaptador para Poster POS.

    Soporta:
      - Autenticación vía OAuth2 access_token (desde POSConnection o PosterIntegration).
      - Descarga diaria de transacciones (`dash.getTransactions`).
      - Normalización de webhooks y payloads de Poster al formato estándar Simbionte.
    """

    DEFAULT_API_BASE: str = "https://joinposter.com/api"

    def _get_account_name(self) -> str:
        account = str(getattr(self.connection, "merchant_id", "") or "").strip()
        if account:
            return account
        user_id = getattr(self.connection, "user_id", None)
        if user_id:
            from .models import PosterIntegration

            integration = (
                PosterIntegration.objects.filter(tenant__owner_id=user_id, is_active=True)
                .only("poster_account_name")
                .first()
            )
            if integration and integration.poster_account_name:
                return integration.poster_account_name.strip()
        return ""

    def _get_access_token(self) -> str:
        token = str(getattr(self.connection, "access_token", "") or "").strip()
        if token:
            return token
        user_id = getattr(self.connection, "user_id", None)
        if user_id:
            from .models import PosterIntegration

            integration = PosterIntegration.objects.filter(
                tenant__owner_id=user_id, is_active=True
            ).first()
            if integration and integration.access_token:
                return integration.access_token.strip()
        return ""

    def _get_api_base_url(self) -> str:
        account = self._get_account_name()
        if account and _POSTER_ACCOUNT_NAME_RE.fullmatch(account):
            return f"https://{account}.joinposter.com/api"
        return self.DEFAULT_API_BASE

    def _safe_get(self, endpoint: str, params: dict[str, Any]) -> Any:
        """
        Ejecuta GET contra Poster POS sanitizando cualquier `HTTPError` o
        `RequestException` para evitar filtrar `?token=<access_token>` en logs
        o tracebacks (mensaje, `__cause__`, `__context__`, `response`, `request`).
        """
        url = f"{self._get_api_base_url()}/{endpoint.lstrip('/')}"
        sanitized_exc: Exception | None = None
        try:
            response = requests.get(
                url, params=params, timeout=HTTP_TIMEOUT, allow_redirects=False
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", "unknown")
            sanitized_exc = requests.exceptions.HTTPError(
                f"[Poster] Error HTTP {status_code} en endpoint '{endpoint}'."
            )
        except requests.exceptions.RequestException as exc:
            sanitized_exc = requests.exceptions.RequestException(
                f"[Poster] Error de red en endpoint '{endpoint}' ({type(exc).__name__})."
            )
        if sanitized_exc is not None:
            sanitized_exc.__cause__ = None
            sanitized_exc.__context__ = None
            raise sanitized_exc from None

    def authenticate(self) -> bool:
        """
        Verifica el token OAuth de Poster POS contra `settings.getAllSettings`.
        """
        token = self._get_access_token()
        if not token:
            raise ConnectionError("Poster: access_token no configurado.")

        if settings.USE_MOCK_POS_DATA:
            logger.info(
                "[Poster] 🟡 MOCK: Autenticación simulada exitosa para connection=%s",
                getattr(self.connection, "id", None),
            )
            return True

        payload = self._safe_get("settings.getAllSettings", params={"token": token})
        if isinstance(payload, dict) and payload.get("error"):
            raise ConnectionError(f"Poster API error: {payload.get('message') or payload.get('error')}")
        return True

    def fetch_daily_sales(self, date: Any = None) -> list[dict]:
        """
        Obtiene las transacciones cerradas de Poster POS para la fecha indicada.
        """
        target_date = date or timezone.now()

        if settings.USE_MOCK_POS_DATA:
            logger.info(
                "[Poster] 🟡 MOCK: Retornando ventas de ejemplo para date=%s",
                target_date.date(),
            )
            mock_transactions = [
                {
                    "transaction_id": f"POSTER-MOCK-{target_date.strftime('%Y%m%d')}-001",
                    "date_close": target_date.isoformat(),
                    "sum": 44.00,
                    "payed_type": "Card",
                    "products": [
                        {"product_name": "Menú del Día", "num": 2, "pvp_sin_iva": 18.18, "iva": 10},
                        {"product_name": "Café Espresso", "num": 2, "pvp_sin_iva": 1.82, "iva": 10},
                    ],
                }
            ]
            return [self._normalize_poster_transaction(t) for t in mock_transactions]

        token = self._get_access_token()
        if not token:
            raise ConnectionError("Poster: access_token no configurado.")

        date_str = target_date.strftime("%Y%m%d")
        raw_response = self._safe_get(
            "dash.getTransactions",
            params={
                "token": token,
                "dateFrom": date_str,
                "dateTo": date_str,
                "include_products": "true",
            },
        )
        transactions = raw_response.get("response", []) if isinstance(raw_response, dict) else []
        return [
            self._normalize_poster_transaction(tx)
            for tx in transactions
            if isinstance(tx, dict) and (tx.get("transaction_id") or tx.get("id"))
        ]

    def normalize_webhook_payload(self, raw_payload: dict) -> dict | None:
        """
        Normaliza un webhook o transacción de Poster POS al formato estándar Simbionte.
        """
        if not isinstance(raw_payload, dict):
            return None

        action = raw_payload.get("action")
        if action is not None and str(action).lower() != "closed":
            logger.info("[Poster] Evento webhook ignorado (action=%s).", action)
            return None

        tx_id = (
            raw_payload.get("transaction_id")
            or raw_payload.get("object_id")
            or raw_payload.get("id")
        )
        if not tx_id:
            logger.warning("[Poster] Webhook inválido: falta transaction_id / object_id.")
            return None

        return self._normalize_poster_transaction(raw_payload)

    @staticmethod
    def _parse_poster_timestamp(raw_ts: Any) -> str:
        if isinstance(raw_ts, (int, float)) or (isinstance(raw_ts, str) and raw_ts.strip().isdigit()):
            epoch_val = int(raw_ts)
            if epoch_val > 10_000_000_000:
                epoch_val = epoch_val // 1000
            return datetime.datetime.fromtimestamp(epoch_val, tz=datetime.timezone.utc).isoformat()
        if isinstance(raw_ts, datetime.datetime):
            return raw_ts.isoformat()
        if isinstance(raw_ts, str) and raw_ts.strip():
            return raw_ts.strip()
        return timezone.now().isoformat()

    def _normalize_poster_transaction(self, tx: dict) -> dict:
        tx_id = str(tx.get("transaction_id") or tx.get("object_id") or tx.get("id"))
        raw_ts = tx.get("date_close") or tx.get("closed_at") or tx.get("fecha") or tx.get("date_start")
        fecha = self._parse_poster_timestamp(raw_ts)

        raw_total = tx.get("total")
        if raw_total is None:
            raw_total = tx.get("total_amount")
        if raw_total is None:
            raw_total = tx.get("sum")

        if raw_total is not None:
            total_con_iva = float(_safe_decimal(raw_total, Decimal("0.00"), "poster_total"))
        elif tx.get("payed_sum") is not None:
            # Poster API `dash.getTransactions` expresa `payed_sum` en céntimos.
            payed_cents = _safe_decimal(tx.get("payed_sum"), Decimal("0.00"), "poster_payed_sum")
            total_con_iva = float((payed_cents / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        else:
            total_con_iva = 0.0

        line_items: list[dict[str, Any]] = []
        raw_items = tx.get("products") or tx.get("line_items") or []
        if isinstance(raw_items, list):
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                nombre = str(
                    item.get("product_name") or item.get("name") or item.get("nombre") or "Producto Poster"
                )
                try:
                    cantidad = float(item.get("num") or item.get("quantity") or item.get("cantidad") or 1.0)
                except (ValueError, TypeError):
                    cantidad = 1.0
                try:
                    iva_pct = int(float(item.get("tax_value") or item.get("iva") or item.get("iva_percentage") or 10))
                except (ValueError, TypeError):
                    iva_pct = 10

                if item.get("pvp_sin_iva") is not None or item.get("precio_unitario") is not None:
                    raw_unit = item.get("pvp_sin_iva") if item.get("pvp_sin_iva") is not None else item.get("precio_unitario")
                    precio_unitario = float(_safe_decimal(raw_unit, Decimal("0.00"), "poster_unit_price"))
                elif item.get("product_sum") is not None:
                    # En Poster API `product_sum` viene en céntimos con IVA.
                    line_gross = float(_safe_decimal(item.get("product_sum"), Decimal("0.00"), "poster_product_sum")) / 100.0
                    divisor = 1.0 + (iva_pct / 100.0)
                    qty_safe = cantidad if cantidad > 0 else 1.0
                    precio_unitario = round((line_gross / divisor) / qty_safe, 2)
                else:
                    precio_unitario = 0.0

                line_items.append(
                    build_line_item(
                        nombre=nombre,
                        cantidad=cantidad,
                        precio_unitario=precio_unitario,
                        iva_percentage=iva_pct,
                    )
                )

        if tx.get("total_tax") is not None:
            total_tax = float(_safe_decimal(tx.get("total_tax"), Decimal("0.00"), "poster_total_tax"))
        elif line_items:
            total_tax = round(sum(i["tax_amount"] for i in line_items), 2)
        else:
            base_sin_iva = round(total_con_iva / 1.10, 2)
            total_tax = round(total_con_iva - base_sin_iva, 2)
            line_items = [
                build_line_item(
                    nombre="Venta Poster POS",
                    cantidad=1,
                    precio_unitario=base_sin_iva,
                    iva_percentage=10,
                )
            ]

        return {
            "ticket_number": tx_id,
            "fecha": fecha,
            "total": round(total_con_iva, 2),
            "total_tax": round(total_tax, 2),
            "line_items": line_items,
            "raw_payload": tx,
        }


# ---------------------------------------------------------------------------
# Generic / Fallback POS Client
# ---------------------------------------------------------------------------

class GenericPOSClient(BasePOSClient):
    """Cliente genérico para TPVs basados en API REST o Lightspeed."""

    def authenticate(self) -> bool:
        return bool(self.connection.api_key or self.connection.access_token)

    def fetch_daily_sales(self, target_date: Any = None) -> list[dict[str, Any]]:
        return []

    def normalize_webhook_payload(self, raw_payload: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(raw_payload, dict):
            return None
        ticket_id = raw_payload.get("id") or raw_payload.get("ticket_number")
        if not ticket_id:
            return None
        total = float(raw_payload.get("total") or 0.0)
        base_sin_iva = round(total / 1.10, 2)
        default_tax = round(total - base_sin_iva, 2)
        raw_total_tax = raw_payload.get("total_tax")
        total_tax = float(raw_total_tax) if raw_total_tax is not None else default_tax
        raw_items = raw_payload.get("line_items")
        line_items = (
            raw_items
            if isinstance(raw_items, list) and raw_items
            else [build_line_item("Consumo General", 1.0, base_sin_iva, 10)]
        )
        return {
            "ticket_number": str(ticket_id),
            "fecha": raw_payload.get("fecha") or timezone.now().isoformat(),
            "total": total,
            "total_tax": total_tax,
            "line_items": line_items,
            "raw_payload": raw_payload,
        }


# ---------------------------------------------------------------------------
# POSClientFactory — Instancia el cliente correcto por provider_name
# ---------------------------------------------------------------------------

class POSClientFactory:
    """
    Factory que mapea el provider_name del modelo POSConnection
    a la implementación concreta del cliente POS correspondiente.

    Uso:
        client = POSClientFactory.get_client(connection)
        client.authenticate()
        sales = client.fetch_daily_sales()
    """

    _REGISTRY: dict[str, type[BasePOSClient]] = {
        "AGORA":      AgoraClient,
        "REDSYS":     RedsysClient,
        "SQUARE":     SquareClient,
        "POSTER":     PosterClient,
        "LIGHTSPEED": GenericPOSClient,
        "GENERIC":    GenericPOSClient,
    }

    @classmethod
    def get_client(cls, connection: Any) -> BasePOSClient:
        """
        Instancia el cliente POS correcto para la conexión dada.
        """
        from django.conf import settings
        if getattr(settings, "TESTNET_MODE", False):
            return TestnetPOSClient(connection)

        provider = connection.provider_name
        client_class = cls._REGISTRY.get(provider)
        if not client_class:
            raise ValueError(
                f"[POSClientFactory] Proveedor '{provider}' no registrado. "
                f"Proveedores disponibles: {list(cls._REGISTRY.keys())}"
            )
        logger.debug(
            "[POSFactory] Instanciando %s para connection=%s (mock=%s)",
            client_class.__name__,
            connection.id,
            settings.USE_MOCK_POS_DATA,
        )
        return client_class(connection)

class TestnetPOSClient(BasePOSClient):
    def authenticate(self) -> bool:
        return True

    def fetch_daily_sales(self, date=None) -> list[dict]:
        import json
        import os
        from django.conf import settings
        logger.info("[POS TESTNET] Interceptando fetch de ventas del TPV...")
        fixture_path = os.path.join(settings.BASE_DIR, "ai_core", "tests", "fixtures", "mock_pos_data.json")
        try:
            with open(fixture_path, "r") as f:
                return json.load(f).get("tickets", [])
        except Exception as e:
            logger.error(f"[POS TESTNET] Error inyectando mocks de TPV: {e}")
            return []

    def normalize_webhook_payload(self, raw_payload: dict) -> dict | None:
        return None


# ---------------------------------------------------------------------------
# UnifiedPOSQueryService — Consulta Unificada y Reconciliación TPV/Poster
# ---------------------------------------------------------------------------

class UnifiedPOSQueryService:
    """
    Servicio canónico de consulta y reconciliación TPV por `Restaurant`.

    Unifica los dos esquemas históricos de ventas TPV en Simbionte:
      1. `POSSaleRecord` (Ágora, Redsys, Square, Lightspeed, Generic y Poster normalizado),
         aislado por `connection__user_id=restaurant.owner_id`.
      2. `POSReceipt` (tickets inmutables de webhook Poster POS),
         aislado por `tenant_id=restaurant.pk`.

    Garantías:
      - Aislamiento estricto multi-tenant: exige un `Restaurant` válido y filtra
        ambos modelos exclusivamente por pertenencia al tenant.
      - Cero doble conteo: excluye de las consultas `POSReceipt` cualquier
        `poster_transaction_id` ya reflejado en `POSSaleRecord` (o marcado `is_reconciled=True`),
        tanto antes como después de ejecutar `reconcile_poster_receipts`.
    """

    @staticmethod
    def _assert_restaurant(restaurant: Any) -> int:
        if restaurant is None or not getattr(restaurant, "pk", None):
            raise ValueError("UnifiedPOSQueryService requiere una instancia persistida de Restaurant.")
        return int(restaurant.pk)

    @classmethod
    def _extract_receipt_normalized_data(cls, receipt: Any, poster_client: PosterClient) -> dict[str, Any]:
        raw = receipt.raw_payload if isinstance(receipt.raw_payload, dict) else {}
        normalized = poster_client.normalize_webhook_payload(raw) if raw else None

        total_dec = _safe_decimal(receipt.total_amount, Decimal("0.00"), "receipt_total_amount")
        if normalized and normalized.get("line_items"):
            line_items = normalized["line_items"]
            tax_dec = _safe_decimal(normalized.get("total_tax"), Decimal("0.00"), "receipt_tax")
        else:
            net_est = (total_dec / Decimal("1.10")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tax_dec = (total_dec - net_est).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            line_items = [
                build_line_item(
                    nombre=f"Venta Poster POS ({receipt.payment_method or 'TPV'})",
                    cantidad=1,
                    precio_unitario=float(net_est),
                    iva_percentage=10,
                )
            ]

        return {
            "ticket_number": str(receipt.poster_transaction_id),
            "fecha": receipt.closed_at or timezone.now(),
            "total": total_dec,
            "total_tax": tax_dec,
            "line_items": line_items,
            "raw_payload": raw,
        }

    @classmethod
    @transaction.atomic
    def reconcile_poster_receipts(cls, restaurant: Any) -> dict[str, int]:
        """
        Reconcilia `POSReceipt` pendientes (`is_reconciled=False`) hacia `POSSaleRecord`
        de forma idempotente y atómica, evitando duplicados y doble conteo.
        """
        from .models import POSConnection, POSReceipt, POSSaleRecord, PosterIntegration

        cls._assert_restaurant(restaurant)
        unreconciled = list(
            POSReceipt.objects.select_for_update()
            .filter(tenant=restaurant, is_reconciled=False)
            .order_by("closed_at", "id")
        )
        if not unreconciled:
            return {
                "reconciled_count": 0,
                "created_sale_records": 0,
                "skipped_existing": 0,
            }

        owner_id = getattr(restaurant, "owner_id", None)
        if not owner_id:
            raise ValueError("El restaurante no tiene propietario asociado para reconciliar tickets Poster.")

        poster_integration = (
            PosterIntegration.objects.filter(tenant=restaurant)
            .only("poster_account_name", "is_active")
            .first()
        )
        poster_conn, _ = POSConnection.objects.get_or_create(
            user_id=owner_id,
            provider_name=POSConnection.Provider.POSTER,
            defaults={
                "merchant_id": poster_integration.poster_account_name if poster_integration else "",
                "is_active": poster_integration.is_active if poster_integration else True,
                "sync_status": POSConnection.SyncStatus.COMPLETED,
                "last_sync": timezone.now(),
            },
        )
        poster_client = PosterClient(poster_conn)

        reconciled_count = 0
        created_sale_records = 0
        skipped_existing = 0

        for receipt in unreconciled:
            sale_payload = cls._extract_receipt_normalized_data(receipt, poster_client)
            _, created = POSSaleRecord.objects.get_or_create(
                connection=poster_conn,
                ticket_number=sale_payload["ticket_number"],
                defaults={
                    "fecha": sale_payload["fecha"],
                    "total": sale_payload["total"],
                    "total_tax": sale_payload["total_tax"],
                    "line_items": sale_payload["line_items"],
                    "raw_payload": sale_payload["raw_payload"],
                    "source": "WEBHOOK",
                },
            )
            if created:
                created_sale_records += 1
            else:
                skipped_existing += 1

            receipt.is_reconciled = True
            receipt.save(update_fields=["is_reconciled"])
            reconciled_count += 1

        return {
            "reconciled_count": reconciled_count,
            "created_sale_records": created_sale_records,
            "skipped_existing": skipped_existing,
        }

    @classmethod
    def _get_scoped_querysets(
        cls,
        restaurant: Any,
        *,
        start_dt: Any = None,
        end_dt: Any = None,
        target_date: Any = None,
    ):
        from .models import POSConnection, POSReceipt, POSSaleRecord

        restaurant_id = cls._assert_restaurant(restaurant)
        owner_id = getattr(restaurant, "owner_id", None)

        if owner_id:
            sale_records_qs = POSSaleRecord.objects.filter(connection__user_id=owner_id)
            existing_poster_tickets = POSSaleRecord.objects.filter(
                connection__user_id=owner_id,
                connection__provider_name=POSConnection.Provider.POSTER,
            ).values_list("ticket_number", flat=True)
        else:
            sale_records_qs = POSSaleRecord.objects.none()
            existing_poster_tickets = POSSaleRecord.objects.none().values_list("ticket_number", flat=True)

        unreconciled_receipts_qs = POSReceipt.objects.filter(
            tenant_id=restaurant_id,
            is_reconciled=False,
        ).exclude(poster_transaction_id__in=existing_poster_tickets)

        if target_date is not None:
            madrid_tz = ZoneInfo("Europe/Madrid")
            if isinstance(target_date, datetime.datetime):
                target_date = (
                    timezone.localtime(target_date, madrid_tz).date()
                    if timezone.is_aware(target_date)
                    else target_date.date()
                )
            day_start = datetime.datetime.combine(target_date, datetime.time.min, tzinfo=madrid_tz)
            day_end = datetime.datetime.combine(target_date, datetime.time.max, tzinfo=madrid_tz)
            sale_records_qs = sale_records_qs.filter(fecha__gte=day_start, fecha__lte=day_end)
            unreconciled_receipts_qs = unreconciled_receipts_qs.filter(
                closed_at__gte=day_start, closed_at__lte=day_end
            )
        if start_dt is not None:
            sale_records_qs = sale_records_qs.filter(fecha__gte=start_dt)
            unreconciled_receipts_qs = unreconciled_receipts_qs.filter(closed_at__gte=start_dt)
        if end_dt is not None:
            sale_records_qs = sale_records_qs.filter(fecha__lte=end_dt)
            unreconciled_receipts_qs = unreconciled_receipts_qs.filter(closed_at__lte=end_dt)

        return sale_records_qs, unreconciled_receipts_qs

    @classmethod
    def get_sales_summary(
        cls,
        restaurant: Any,
        *,
        start_dt: Any = None,
        end_dt: Any = None,
        target_date: Any = None,
    ) -> dict[str, Any]:
        """
        Devuelve agregados exactos en `Decimal` unificando `POSSaleRecord` y `POSReceipt`
        no duplicados para el `Restaurant` dado.
        """
        sale_records_qs, unreconciled_receipts_qs = cls._get_scoped_querysets(
            restaurant,
            start_dt=start_dt,
            end_dt=end_dt,
            target_date=target_date,
        )

        sr_agg = sale_records_qs.aggregate(
            total=Sum("total"),
            tax=Sum("total_tax"),
            count=Count("id"),
        )
        sr_gross = sr_agg["total"] or Decimal("0.00")
        sr_tax = sr_agg["tax"] or Decimal("0.00")
        sr_count = int(sr_agg["count"] or 0)

        receipts_gross = Decimal("0.00")
        receipts_tax = Decimal("0.00")
        receipts_list = list(unreconciled_receipts_qs)
        dummy_poster_client = PosterClient(connection=None)
        for receipt in receipts_list:
            extracted = cls._extract_receipt_normalized_data(receipt, dummy_poster_client)
            receipts_gross += extracted["total"]
            receipts_tax += extracted["total_tax"]

        gross_total = (sr_gross + receipts_gross).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax_total = (sr_tax + receipts_tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        net_total = max(Decimal("0.00"), gross_total - tax_total).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        return {
            "gross_total": gross_total,
            "tax_total": tax_total,
            "net_total": net_total,
            "ticket_count": sr_count + len(receipts_list),
            "sale_records_count": sr_count,
            "unreconciled_receipts_count": len(receipts_list),
        }

    @classmethod
    def get_unified_tickets(
        cls,
        restaurant: Any,
        *,
        start_dt: Any = None,
        end_dt: Any = None,
        target_date: Any = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """
        Lista unificada de tickets normalizados de `POSSaleRecord` y `POSReceipt`
        no conciliados/no duplicados, ordenada por fecha descendente.
        """
        sale_records_qs, unreconciled_receipts_qs = cls._get_scoped_querysets(
            restaurant,
            start_dt=start_dt,
            end_dt=end_dt,
            target_date=target_date,
        )

        tickets: list[dict[str, Any]] = []
        for rec in sale_records_qs.select_related("connection").order_by("-fecha")[:limit]:
            net_val = max(Decimal("0.00"), rec.total - rec.total_tax).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            tickets.append(
                {
                    "source_model": "POSSaleRecord",
                    "id": rec.pk,
                    "provider": rec.connection.provider_name,
                    "ticket_number": rec.ticket_number,
                    "timestamp": rec.fecha,
                    "total": rec.total,
                    "total_tax": rec.total_tax,
                    "net_total": net_val,
                    "line_items": rec.line_items or [],
                }
            )

        dummy_poster_client = PosterClient(connection=None)
        for receipt in unreconciled_receipts_qs.order_by("-closed_at")[:limit]:
            extracted = cls._extract_receipt_normalized_data(receipt, dummy_poster_client)
            net_val = max(Decimal("0.00"), extracted["total"] - extracted["total_tax"]).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            tickets.append(
                {
                    "source_model": "POSReceipt",
                    "id": receipt.pk,
                    "provider": "POSTER",
                    "ticket_number": extracted["ticket_number"],
                    "timestamp": receipt.closed_at,
                    "total": extracted["total"],
                    "total_tax": extracted["total_tax"],
                    "net_total": net_val,
                    "line_items": extracted["line_items"],
                }
            )

        tickets.sort(key=lambda item: item["timestamp"], reverse=True)
        return tickets[:limit]

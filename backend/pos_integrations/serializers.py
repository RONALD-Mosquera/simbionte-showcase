"""
pos_integrations/serializers.py
---------------------------------
Serializadores DRF para el módulo de integración de TPVs.

Seguridad:
  - Campos cifrados (api_key, access_token, refresh_token) son write_only.
    Nunca se devuelven en respuestas GET para no exponer tokens.
  - validate_api_url implementa defensa Anti-SSRF de grado militar:
    * Requiere esquema https:// (no http://, no file://, etc.)
    * Resuelve el hostname a IP real vía socket (defiende contra DNS Rebinding)
    * Rechaza rangos privados, loopback, link-local y reservados (RFC 1918)
    * Bloquea IPs decimales, hexadecimales y otras codificaciones de evasión
"""

import ipaddress
import socket
from urllib.parse import urlparse

from rest_framework import serializers

from .models import POSConnection, POSSaleRecord


# ---------------------------------------------------------------------------
# Validador Anti-SSRF — Defensa de Grado Militar para api_url
# ---------------------------------------------------------------------------

def validate_ssrf_safe_url(value: str) -> str:
    """
    Valida que una URL sea segura para ser accedida por el servidor,
    bloqueando ataques de Server-Side Request Forgery (SSRF).

    Estrategia de defensa en 3 capas:
      1. Esquema: Solo acepta HTTPS. Bloquea http://, file://, ftp://, etc.
      2. Resolución DNS: Extrae el hostname y lo resuelve a IP real usando
         socket.gethostbyname(), defendiéndose de DNS Rebinding (el atacante
         configura su propio DNS para que apunte a 169.254.x.x).
      3. Validación IP: Convierte la IP a ipaddress.ip_address() y rechaza
         cualquier dirección privada, de loopback, link-local, multicast
         o reservada. Esto bloquea:
         - 127.0.0.1 / ::1 (loopback)
         - 10.x.x.x, 172.16-31.x.x, 192.168.x.x (RFC 1918 privadas)
         - 169.254.x.x (link-local / metadatos AWS/Railway)
         - 100.64.x.x / 198.18.x.x (shared address space)

    Args:
        value: La URL a validar.

    Returns:
        La URL original (sin modificar) si es segura.

    Raises:
        serializers.ValidationError: Si la URL es insegura o no resolvible.
    """
    if not value:
        return value

    # --- Capa 1: Solo HTTPS ---
    parsed = urlparse(value)
    if parsed.scheme != "https":
        raise serializers.ValidationError(
            "La URL del TPV debe comenzar con https://. "
            "Las conexiones HTTP no cifradas no están permitidas por seguridad."
        )

    hostname = parsed.hostname
    if not hostname:
        raise serializers.ValidationError(
            "La URL del TPV no contiene un hostname válido."
        )

    # --- Capa 2: Resolución DNS real (Anti-DNS-Rebinding IPv4/IPv6) ---
    try:
        addr_info = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as err:
        raise serializers.ValidationError(
            f"No se pudo resolver el hostname '{hostname}'. "
            "Verifica que la URL del TPV sea correcta y accesible."
        ) from err

    if not addr_info:
        raise serializers.ValidationError(
            f"No se pudo resolver ninguna IP para el hostname '{hostname}'."
        )

    # --- Capa 3: Validación de rangos IPv4/IPv6/ipv4_mapped (Anti-SSRF) ---
    for entry in addr_info:
        raw_ip = str(entry[4][0]).split("%", 1)[0]
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
        except ValueError as err:
            raise serializers.ValidationError(
                f"La IP resuelta '{raw_ip}' no es un formato de IP válido."
            ) from err

        candidates = [ip_obj]
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            candidates.append(ip_obj.ipv4_mapped)

        for candidate in candidates:
            if candidate.is_private:
                raise serializers.ValidationError(
                    f"La URL del TPV resuelve a una IP privada ({raw_ip}), "
                    "lo que no está permitido por razones de seguridad. "
                    "Contacta a soporte si necesitas configurar una VPN autorizada."
                )
            if candidate.is_loopback:
                raise serializers.ValidationError(
                    f"La URL del TPV resuelve a una IP de loopback ({raw_ip}). "
                    "No se permiten conexiones a localhost o ::1."
                )
            if candidate.is_link_local:
                raise serializers.ValidationError(
                    f"La URL del TPV resuelve a una IP link-local ({raw_ip}). "
                    "Las IPs 169.254.x.x/fe80:: incluyen metadatos de servidores cloud. "
                    "Acceso bloqueado."
                )
            if candidate.is_multicast:
                raise serializers.ValidationError(
                    f"La URL del TPV resuelve a una IP multicast ({raw_ip}), "
                    "lo que no está permitido."
                )
            if candidate.is_reserved or candidate.is_unspecified:
                raise serializers.ValidationError(
                    f"La URL del TPV resuelve a una IP reservada ({raw_ip}). "
                    "Rango no permitido."
                )

    return value


# ---------------------------------------------------------------------------
# POSConnectionSerializer — CRUD de conexiones de TPV
# ---------------------------------------------------------------------------

class POSConnectionSerializer(serializers.ModelSerializer):
    """
    Serializer para la gestión de conexiones POS.

    En lectura (GET /api/v1/pos/connections/):
      - Devuelve metadatos de la conexión (provider, status, last_sync, api_url).
      - OMITE todos los campos sensibles (api_key, tokens).

    En escritura (POST /api/v1/pos/connect/):
      - Acepta api_key, merchant_id, api_url y opcionalmente access_token.
      - El user se asigna automáticamente desde request.user en la vista.
    """

    # Campos write-only: se aceptan al crear/actualizar pero nunca se devuelven
    api_key = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        style={"input_type": "password"},
        help_text="API Key del TPV. Se cifra inmediatamente antes de persistir.",
    )
    access_token = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        style={"input_type": "password"},
        help_text="Token de acceso OAuth2 (ej. Square). Se cifra antes de persistir.",
    )
    refresh_token = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        style={"input_type": "password"},
        help_text="Token de renovación OAuth2. Se cifra antes de persistir.",
    )

    # Campo de conveniencia: muestra el nombre legible del proveedor
    provider_display = serializers.CharField(
        source="get_provider_name_display",
        read_only=True,
    )
    sync_status_display = serializers.CharField(
        source="get_sync_status_display",
        read_only=True,
    )

    class Meta:
        model = POSConnection
        fields = [
            "id",
            "provider_name",
            "provider_display",
            "merchant_id",
            "api_url",
            # Tokens solo de escritura (no se devuelven en GET)
            "api_key",
            "access_token",
            "refresh_token",
            # Estado
            "is_active",
            "sync_status",
            "sync_status_display",
            "last_sync",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "sync_status",
            "sync_status_display",
            "last_sync",
            "created_at",
            "updated_at",
        ]

    def validate_api_url(self, value: str) -> str:
        """
        Aplica el validador Anti-SSRF de grado militar sobre el campo api_url.
        Delega en la función standalone para que sea reutilizable en tests.
        """
        return validate_ssrf_safe_url(value)


# ---------------------------------------------------------------------------
# POSSaleRecordSerializer — Consulta de registros de ventas
# ---------------------------------------------------------------------------

class POSSaleRecordSerializer(serializers.ModelSerializer):
    """
    Serializer de solo lectura para los registros de ventas POS.
    El frontend usa esto para visualizar el histórico y alimentar los KPIs de IA.
    """

    connection_provider = serializers.CharField(
        source="connection.get_provider_name_display",
        read_only=True,
    )

    class Meta:
        model = POSSaleRecord
        fields = [
            "id",
            "connection",
            "connection_provider",
            "ticket_number",
            "fecha",
            "total",
            "total_tax",
            "line_items",
            "source",
            "created_at",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# POSConnectSerializer — Input de conexión inicial (POST /connect/)
# ---------------------------------------------------------------------------

class POSConnectSerializer(serializers.Serializer):
    """
    Serializer para el endpoint de alta de una conexión POS.
    Valida la entrada del usuario antes de crear el POSConnection.
    """

    provider_name = serializers.ChoiceField(
        choices=POSConnection.Provider.choices,
        help_text="Proveedor del TPV a conectar.",
    )
    api_key = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        style={"input_type": "password"},
    )
    access_token = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        style={"input_type": "password"},
    )
    refresh_token = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        style={"input_type": "password"},
    )
    merchant_id = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="ID de terminal/comercio enviado por el TPV en los webhooks.",
    )
    api_url = serializers.URLField(
        required=False,
        allow_null=True,
        default=None,
        help_text=(
            "URL base de la API del TPV (ej. https://cloud.agorapos.com/api/v1/cliente_123). "
            "Requerida para Ágora y sistemas on-premise. "
            "Solo se acepta HTTPS. Validada contra SSRF."
        ),
    )

    def validate_api_url(self, value: str | None) -> str | None:
        """
        Aplica el validador Anti-SSRF de grado militar sobre el campo api_url.
        Permite None (campo opcional para Square/Redsys que usan URL centralizada).
        """
        if not value:
            return value
        return validate_ssrf_safe_url(value)

    def validate(self, attrs: dict) -> dict:
        provider = attrs.get("provider_name")
        api_key = attrs.get("api_key", "")
        access_token = attrs.get("access_token", "")
        api_url = attrs.get("api_url")

        # Ágora y sistemas on-premise requieren API Key y api_url
        if provider in ("AGORA", "LIGHTSPEED") and not api_key:
            raise serializers.ValidationError(
                {"api_key": f"{provider} requiere una API Key para conectarse."}
            )
        if provider == "AGORA" and not api_url:
            raise serializers.ValidationError(
                {
                    "api_url": (
                        "Ágora requiere la URL de tu instalación del TPV "
                        "(ej. https://cloud.agorapos.com/api/v1/tu_cliente)."
                    )
                }
            )

        # TPV genérico solo requiere API Key
        if provider == "GENERIC" and not api_key:
            raise serializers.ValidationError(
                {"api_key": "El TPV Genérico requiere una API Key."}
            )

        # Square requiere Personal Access Token (Bearer)
        if provider == "SQUARE" and not access_token:
            raise serializers.ValidationError(
                {"access_token": "Square requiere un Personal Access Token."}
            )

        return attrs

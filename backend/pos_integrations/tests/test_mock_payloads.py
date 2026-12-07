"""
pos_integrations/tests/test_mock_payloads.py
---------------------------------------------
Suite de pruebas Mock-First para el módulo de integración de TPVs.

Metodología:
  - Payloads estáticos que simulan las respuestas REALES de cada TPV.
  - No requieren claves de API ni acceso a internet.
  - Validan la normalización de IVA, idempotencia, enrutamiento de webhook y atomicidad.

Ejecutar:
    python manage.py test pos_integrations.tests.test_mock_payloads -v 2
    # o con pytest:
    pytest backend/pos_integrations/tests/test_mock_payloads.py -v
"""

from unittest.mock import MagicMock, patch

from django.test import TestCase
from rest_framework.test import APIClient


# ---------------------------------------------------------------------------
# Payloads estáticos (simulan respuestas reales de los TPVs)
# ---------------------------------------------------------------------------

MOCK_AGORA_TICKET = {
    "id": "AGORA-TEST-20240815-001",
    "fecha": "2024-08-15T13:30:00+02:00",
    "total_con_iva": 58.30,
    "lineas": [
        {"nombre": "Entrecot 300gr",    "cantidad": 1, "pvp_sin_iva": 22.73, "iva": 10},
        {"nombre": "Ensalada César",    "cantidad": 1, "pvp_sin_iva": 9.09,  "iva": 10},
        {"nombre": "Agua Mineral 50cl", "cantidad": 2, "pvp_sin_iva": 1.36,  "iva": 10},
        {"nombre": "Café Solo",         "cantidad": 2, "pvp_sin_iva": 0.91,  "iva": 10},
    ],
    "merchant_id": "REST-001",
}

MOCK_AGORA_WEBHOOK = {
    "id": "AGORA-WEBHOOK-20240815-002",
    "fecha": "2024-08-15T14:00:00+02:00",
    "total_con_iva": 24.50,
    "lineas": [
        {"nombre": "Hamburguesa Premium", "cantidad": 1, "pvp_sin_iva": 12.73, "iva": 10},
        {"nombre": "Cerveza Artesanal",   "cantidad": 2, "pvp_sin_iva": 4.09,  "iva": 10},
    ],
    "merchant_id": "REST-001",
}

MOCK_REDSYS_WEBHOOK = {
    "Ds_Order":             "REDSYS-20240815-003",
    "Ds_Amount":            "7250",          # 72.50€ en céntimos
    "Ds_MerchantCode":      "REST-001",
    "Ds_MerchantParameters": "base64encodedparams==",
    "Ds_Signature":         "mockedsignature",
}

MOCK_SQUARE_ORDER = {
    "id": "SQUARE-TEST-20240815-004",
    "created_at": "2024-08-15T15:00:00Z",
    "total_money":     {"amount": 5820, "currency": "EUR"},
    "total_tax_money": {"amount": 529,  "currency": "EUR"},
    "location_id": "SQUARE-MERCHANT-001",
    "line_items": [
        {
            "name": "Burger Clásica",
            "quantity": "2",
            "base_price_money": {"amount": 1500, "currency": "EUR"},
            "applied_taxes": [{"percentage": "10"}],
        },
        {
            "name": "Patatas Fritas",
            "quantity": "2",
            "base_price_money": {"amount": 410, "currency": "EUR"},
            "applied_taxes": [{"percentage": "10"}],
        },
    ],
}

MOCK_SQUARE_WEBHOOK = {
    "data": {
        "object": {
            "order": MOCK_SQUARE_ORDER,
        }
    },
    "merchant_id": "SQUARE-MERCHANT-001",
}


# ---------------------------------------------------------------------------
# Tests de Normalización por Proveedor
# ---------------------------------------------------------------------------

class TestBuildLineItem(TestCase):
    """Tests para la función helper de construcción de líneas de ticket."""

    def test_calcula_tax_amount_correctamente(self):
        from pos_integrations.services import build_line_item
        item = build_line_item(nombre="Entrecot", cantidad=1, precio_unitario=22.73, iva_percentage=10)
        self.assertEqual(item["nombre"], "Entrecot")
        self.assertEqual(item["cantidad"], 1.0)
        self.assertEqual(item["precio_unitario"], 22.73)
        self.assertEqual(item["iva_percentage"], 10)
        self.assertAlmostEqual(item["tax_amount"], 2.27, places=2)

    def test_iva_21_para_productos_no_hosteleria(self):
        from pos_integrations.services import build_line_item
        item = build_line_item(nombre="Libro", cantidad=1, precio_unitario=10.0, iva_percentage=21)
        self.assertEqual(item["iva_percentage"], 21)
        self.assertAlmostEqual(item["tax_amount"], 2.10, places=2)

    def test_iva_4_para_productos_basicos(self):
        from pos_integrations.services import build_line_item
        item = build_line_item(nombre="Pan", cantidad=2, precio_unitario=1.00, iva_percentage=4)
        self.assertAlmostEqual(item["tax_amount"], 0.08, places=2)


class TestAgoraClientNormalization(TestCase):
    """Tests de normalización del payload de Ágora TPV."""

    def setUp(self):
        """Crea un mock de POSConnection para evitar acceso a BD."""
        self.mock_connection = MagicMock()
        self.mock_connection.api_key = "test-api-key-agora"
        self.mock_connection.provider_name = "AGORA"
        self.mock_connection.id = 1

    def test_normaliza_ticket_agora_correctamente(self):
        from pos_integrations.services import AgoraClient
        client = AgoraClient(self.mock_connection)
        result = client._normalize_agora_ticket(MOCK_AGORA_TICKET)

        self.assertEqual(result["ticket_number"], "AGORA-TEST-20240815-001")
        self.assertEqual(result["total"], 58.30)
        self.assertEqual(len(result["line_items"]), 4)
        # Verificar que el IVA se calcula para cada línea
        for item in result["line_items"]:
            self.assertIn("tax_amount", item)
            self.assertIn("iva_percentage", item)
            self.assertEqual(item["iva_percentage"], 10)

    def test_total_tax_es_suma_de_line_items(self):
        from pos_integrations.services import AgoraClient
        client = AgoraClient(self.mock_connection)
        result = client._normalize_agora_ticket(MOCK_AGORA_TICKET)

        total_tax_calculado = round(sum(i["tax_amount"] for i in result["line_items"]), 2)
        self.assertAlmostEqual(result["total_tax"], total_tax_calculado, places=2)

    def test_normalize_webhook_devuelve_none_sin_id(self):
        from pos_integrations.services import AgoraClient
        client = AgoraClient(self.mock_connection)
        result = client.normalize_webhook_payload({"sin_id": True})
        self.assertIsNone(result)

    def test_normalize_webhook_agora_correcto(self):
        from pos_integrations.services import AgoraClient
        client = AgoraClient(self.mock_connection)
        result = client.normalize_webhook_payload(MOCK_AGORA_WEBHOOK)

        self.assertIsNotNone(result)
        self.assertEqual(result["ticket_number"], "AGORA-WEBHOOK-20240815-002")
        self.assertEqual(len(result["line_items"]), 2)


class TestRedsysClientNormalization(TestCase):
    """Tests de normalización del payload de Redsys."""

    def setUp(self):
        self.mock_connection = MagicMock()
        self.mock_connection.provider_name = "REDSYS"
        self.mock_connection.id = 2

    def test_convierte_centimos_a_euros(self):
        from pos_integrations.services import RedsysClient
        client = RedsysClient(self.mock_connection)
        result = client.normalize_webhook_payload(MOCK_REDSYS_WEBHOOK)

        self.assertIsNotNone(result)
        self.assertEqual(result["ticket_number"], "REDSYS-20240815-003")
        self.assertAlmostEqual(result["total"], 72.50, places=2)

    def test_redsys_crea_linea_generica_con_iva(self):
        from pos_integrations.services import RedsysClient
        client = RedsysClient(self.mock_connection)
        result = client.normalize_webhook_payload(MOCK_REDSYS_WEBHOOK)

        assert result is not None
        self.assertEqual(len(result["line_items"]), 1)
        self.assertEqual(result["line_items"][0]["iva_percentage"], 10)
        self.assertIn("tax_amount", result["line_items"][0])

    def test_redsys_devuelve_none_sin_campos_obligatorios(self):
        from pos_integrations.services import RedsysClient
        client = RedsysClient(self.mock_connection)
        result = client.normalize_webhook_payload({"incomplete": True})
        self.assertIsNone(result)


class TestSquareClientNormalization(TestCase):
    """Tests de normalización del payload de Square."""

    def setUp(self):
        self.mock_connection = MagicMock()
        self.mock_connection.access_token = "EAAAtest-square-token"
        self.mock_connection.provider_name = "SQUARE"
        self.mock_connection.id = 3

    def test_convierte_centavos_square_a_euros(self):
        from pos_integrations.services import SquareClient
        client = SquareClient(self.mock_connection)
        result = client._normalize_square_order(MOCK_SQUARE_ORDER)

        self.assertEqual(result["ticket_number"], "SQUARE-TEST-20240815-004")
        self.assertAlmostEqual(result["total"], 58.20, places=2)
        self.assertAlmostEqual(result["total_tax"], 5.29, places=2)

    def test_square_normaliza_lineas_con_iva(self):
        from pos_integrations.services import SquareClient
        client = SquareClient(self.mock_connection)
        result = client._normalize_square_order(MOCK_SQUARE_ORDER)

        self.assertEqual(len(result["line_items"]), 2)
        for item in result["line_items"]:
            self.assertEqual(item["iva_percentage"], 10)
            self.assertIn("tax_amount", item)

    def test_normalize_webhook_square_correcto(self):
        from pos_integrations.services import SquareClient
        client = SquareClient(self.mock_connection)
        result = client.normalize_webhook_payload(MOCK_SQUARE_WEBHOOK)
        self.assertIsNotNone(result)
        self.assertEqual(result["ticket_number"], "SQUARE-TEST-20240815-004")

    def test_normalize_webhook_sin_order_devuelve_none(self):
        from pos_integrations.services import SquareClient
        client = SquareClient(self.mock_connection)
        result = client.normalize_webhook_payload({"data": {"object": {}}})
        self.assertIsNone(result)


# ---------------------------------------------------------------------------
# Tests de Idempotencia
# ---------------------------------------------------------------------------

class TestPersistSalesIdempotency(TestCase):
    """
    Tests de idempotencia: el mismo ticket enviado dos veces
    debe crear solo UN registro en la base de datos.
    """

    def setUp(self):
        """Crear usuario y conexión reales en la BD de test."""
        from pos_integrations.models import POSConnection
        from users.models import CustomUser

        self.user = CustomUser.objects.create_user(
            email="test-pos@simbionte.net",
            password="testpass123",
            role="OWNER",
        )
        self.connection = POSConnection.objects.create(
            user=self.user,
            provider_name="AGORA",
            merchant_id="REST-001",
            sync_status="PENDING",
        )

    def test_ticket_duplicado_no_crea_dos_registros(self):
        from pos_integrations.models import POSSaleRecord
        from pos_integrations.services import AgoraClient

        client = AgoraClient(self.connection)
        sales_data = [client._normalize_agora_ticket(MOCK_AGORA_TICKET)]

        # Primera inserción — debe crear 1 registro
        count1 = client.persist_sales(sales_data, source="SYNC")
        self.assertEqual(count1, 1)
        self.assertEqual(POSSaleRecord.objects.filter(connection=self.connection).count(), 1)

        # Segunda inserción del MISMO ticket — debe ignorarlo (idempotencia)
        count2 = client.persist_sales(sales_data, source="WEBHOOK")
        self.assertEqual(count2, 0)  # Nada nuevo creado
        self.assertEqual(POSSaleRecord.objects.filter(connection=self.connection).count(), 1)  # Sigue siendo 1

    def test_tickets_distintos_crean_multiples_registros(self):
        from pos_integrations.models import POSSaleRecord
        from pos_integrations.services import AgoraClient

        client = AgoraClient(self.connection)
        sales = [
            client._normalize_agora_ticket(MOCK_AGORA_TICKET),
            client._normalize_agora_ticket(MOCK_AGORA_WEBHOOK),
        ]

        count = client.persist_sales(sales, source="SYNC")
        self.assertEqual(count, 2)
        self.assertEqual(POSSaleRecord.objects.filter(connection=self.connection).count(), 2)


# ---------------------------------------------------------------------------
# Tests del POSClientFactory
# ---------------------------------------------------------------------------

class TestPOSClientFactory(TestCase):
    """Tests del Factory de clientes POS."""

    def setUp(self):
        self.mock_connection = MagicMock()

    def test_factory_devuelve_agora_client(self):
        from pos_integrations.services import AgoraClient, POSClientFactory
        self.mock_connection.provider_name = "AGORA"
        client = POSClientFactory.get_client(self.mock_connection)
        self.assertIsInstance(client, AgoraClient)

    def test_factory_devuelve_redsys_client(self):
        from pos_integrations.services import POSClientFactory, RedsysClient
        self.mock_connection.provider_name = "REDSYS"
        client = POSClientFactory.get_client(self.mock_connection)
        self.assertIsInstance(client, RedsysClient)

    def test_factory_devuelve_square_client(self):
        from pos_integrations.services import POSClientFactory, SquareClient
        self.mock_connection.provider_name = "SQUARE"
        client = POSClientFactory.get_client(self.mock_connection)
        self.assertIsInstance(client, SquareClient)

    def test_factory_devuelve_poster_client(self):
        from pos_integrations.services import POSClientFactory, PosterClient
        self.mock_connection.provider_name = "POSTER"
        client = POSClientFactory.get_client(self.mock_connection)
        self.assertIsInstance(client, PosterClient)

    def test_factory_lanza_error_proveedor_desconocido(self):
        from pos_integrations.services import POSClientFactory
        self.mock_connection.provider_name = "PROVEEDOR_INEXISTENTE"
        with self.assertRaises(ValueError):
            POSClientFactory.get_client(self.mock_connection)


# ---------------------------------------------------------------------------
# Tests de Serializers
# ---------------------------------------------------------------------------

class TestPOSConnectSerializer(TestCase):
    """Tests de validación del serializer de conexión POS."""

    def test_agora_sin_api_key_invalido(self):
        from pos_integrations.serializers import POSConnectSerializer
        data = {"provider_name": "AGORA", "api_key": ""}
        s = POSConnectSerializer(data=data)
        self.assertFalse(s.is_valid())
        self.assertIn("api_key", s.errors)

    def test_square_sin_access_token_invalido(self):
        from pos_integrations.serializers import POSConnectSerializer
        data = {"provider_name": "SQUARE", "access_token": ""}
        s = POSConnectSerializer(data=data)
        self.assertFalse(s.is_valid())
        self.assertIn("access_token", s.errors)

    def test_agora_con_api_key_valido(self):
        import socket
        from pos_integrations.serializers import POSConnectSerializer
        data = {
            "provider_name": "AGORA",
            "api_key": "valid-agora-key-123",
            "api_url": "https://api.agorapos.com/v1/test",
            "merchant_id": "REST-001",
        }
        fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        with patch("socket.getaddrinfo", return_value=fake_addr):
            s = POSConnectSerializer(data=data)
            self.assertTrue(s.is_valid(), msg=s.errors)


class TestPOSWebhookViewSecurity(TestCase):
    """Tests de resiliencia y validación contra payloads maliciosos o malformados."""

    client: APIClient

    def setUp(self):
        self.client = APIClient()

    def test_webhook_rejects_list_payload_with_400(self):
        """Verifica que un JSON array en lugar de un JSON object devuelva 400 Bad Request y no 500."""
        response = self.client.post(
            "/api/v1/pos/webhooks/agora/",
            data=[{"malicious": "array"}],
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.json())

    def test_webhook_returns_200_for_unknown_merchant(self):
        """Un merchant_id no registrado retorna 200 para evitar reintentos infinitos del TPV."""
        response = self.client.post(
            "/api/v1/pos/webhooks/agora/",
            data={"merchant_id": "UNKNOWN-999", "id": "TICKET-1"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Ignorado", response.json().get("detail", ""))


class POSPermissionsAndWebhookSecurityTests(TestCase):
    client: APIClient

    def setUp(self):
        from users.models import CustomUser, Restaurant

        self.client = APIClient()
        self.owner_pro = CustomUser.objects.create_user(
            email="pos_owner_pro@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.owner_free = CustomUser.objects.create_user(
            email="pos_owner_free@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_plan="FREE",
        )
        self.restaurant = Restaurant.objects.create(
            name="Resto POS PRO", owner=self.owner_pro, is_pro=True
        )
        self.restaurant_free = Restaurant.objects.create(
            name="Resto POS FREE", owner=self.owner_free, is_pro=False
        )
        self.staff = CustomUser.objects.create_user(
            email="pos_staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            is_pro=True,
        )
        self.staff.workplaces.add(self.restaurant)

    def test_pos_connect_and_disconnect_require_owner_and_pro_plan(self):
        from pos_integrations.models import POSConnection

        conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name="REDSYS",
            merchant_id="REDSYS-CONN-1",
            is_active=True,
        )

        for actor in (self.staff, self.owner_free):
            self.client.force_authenticate(user=actor)
            res_conn = self.client.post(
                "/api/v1/pos/connect/",
                data={"provider_name": "REDSYS", "merchant_id": "REDSYS-NEW"},
                format="json",
            )
            self.assertEqual(res_conn.status_code, 403)

            res_disc = self.client.delete(f"/api/v1/pos/disconnect/{conn.id}/")
            self.assertEqual(res_disc.status_code, 403)

    def test_redsys_webhook_hmac_fail_closed_and_no_attribute_error(self):
        import hashlib
        import hmac
        import json
        from django.test import override_settings
        from pos_integrations.models import POSConnection

        secret = "redsys-secret-xyz"
        conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name="REDSYS",
            merchant_id="REDSYS-MERCH-1",
            is_active=True,
        )
        conn.api_key = secret
        conn.save()

        merchant_params = "base64encodedparams=="
        valid_sig = hmac.new(
            secret.encode("utf-8"), merchant_params.encode("utf-8"), hashlib.sha256
        ).hexdigest()

        payload = {
            "Ds_Order": "REDSYS-OK-001",
            "Ds_Amount": "4500",
            "Ds_MerchantCode": "REDSYS-MERCH-1",
            "Ds_MerchantParameters": merchant_params,
            "Ds_Signature": valid_sig,
        }

        with override_settings(
            USE_SANDBOX_MOCKS=False,
            POS_REDSYS_WEBHOOK_SECRET="",
            REDSYS_WEBHOOK_SECRET="",
        ):
            # Firma válida -> 200 (y sin AttributeError por connection.api_secret)
            ok_res = self.client.post(
                "/api/v1/pos/webhooks/redsys/",
                data=json.dumps(payload),
                content_type="application/json",
            )
            self.assertEqual(ok_res.status_code, 200)

            # Firma inválida -> 403
            bad_payload = dict(payload, Ds_Signature="invalid-sig")
            bad_res = self.client.post(
                "/api/v1/pos/webhooks/redsys/",
                data=json.dumps(bad_payload),
                content_type="application/json",
            )
            self.assertEqual(bad_res.status_code, 403)

    def test_square_webhook_hmac_fail_closed(self):
        import base64
        import hashlib
        import hmac
        import json
        from django.test import override_settings
        from pos_integrations.models import POSConnection

        POSConnection.objects.create(
            user=self.owner_pro,
            provider_name="SQUARE",
            merchant_id="SQ-LOC-99",
            is_active=True,
        )
        sq_secret = "square-webhook-secret-99"
        body_dict = {
            "data": {
                "object": {
                    "order": {
                        "id": "SQ-ORDER-1",
                        "created_at": "2026-08-15T15:00:00Z",
                        "total_money": {"amount": 3000, "currency": "EUR"},
                        "total_tax_money": {"amount": 273, "currency": "EUR"},
                        "location_id": "SQ-LOC-99",
                        "line_items": [],
                    }
                }
            }
        }
        raw_body = json.dumps(body_dict).encode("utf-8")
        notification_url = "http://testserver/api/v1/pos/webhooks/square/"
        valid_b64 = base64.b64encode(
            hmac.new(
                sq_secret.encode("utf-8"),
                notification_url.encode("utf-8") + raw_body,
                hashlib.sha256,
            ).digest()
        ).decode("utf-8")

        with override_settings(
            USE_SANDBOX_MOCKS=False,
            POS_SQUARE_WEBHOOK_SECRET=sq_secret,
        ):
            missing_res = self.client.post(
                "/api/v1/pos/webhooks/square/",
                data=raw_body,
                content_type="application/json",
            )
            self.assertEqual(missing_res.status_code, 403)

            invalid_res = self.client.post(
                "/api/v1/pos/webhooks/square/",
                data=raw_body,
                content_type="application/json",
                HTTP_X_SQUARE_HMACSHA256_SIGNATURE="badsignature==",
            )
            self.assertEqual(invalid_res.status_code, 403)

            valid_res = self.client.post(
                "/api/v1/pos/webhooks/square/",
                data=raw_body,
                content_type="application/json",
                HTTP_X_SQUARE_HMACSHA256_SIGNATURE=valid_b64,
            )
            self.assertEqual(valid_res.status_code, 200)

    def test_agora_webhook_hmac_fail_closed(self):
        import hashlib
        import hmac
        import json
        from django.test import override_settings
        from pos_integrations.models import POSConnection

        secret = "agora-wh-secret"
        conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name="AGORA",
            merchant_id="AGORA-M1",
            is_active=True,
        )
        conn.api_key = secret
        conn.save()

        raw_body = json.dumps(
            {
                "id": "AG-100",
                "merchant_id": "AGORA-M1",
                "total_con_iva": 20.0,
                "lineas": [{"nombre": "Tapa", "cantidad": 1, "pvp_sin_iva": 18.18, "iva": 10}],
            }
        ).encode("utf-8")
        sig = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()

        with override_settings(USE_SANDBOX_MOCKS=False, POS_AGORA_WEBHOOK_SECRET=""):
            res_missing = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data=raw_body,
                content_type="application/json",
            )
            self.assertEqual(res_missing.status_code, 403)

            res_ok = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
            )
            self.assertEqual(res_ok.status_code, 200)

    def test_redsys_webhook_non_string_merchant_params_returns_403_not_500(self):
        import json
        from django.test import override_settings
        from pos_integrations.models import POSConnection

        secret = "redsys-type-guard-secret"
        conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name="REDSYS",
            merchant_id="REDSYS-TYPE-1",
            is_active=True,
        )
        conn.api_key = secret
        conn.save()

        with override_settings(
            USE_SANDBOX_MOCKS=False,
            POS_REDSYS_WEBHOOK_SECRET="",
            REDSYS_WEBHOOK_SECRET="",
        ):
            for bad_val in (123, None, ["a"], {"k": "v"}):
                payload = {
                    "Ds_Order": "REDSYS-BAD-TYPE",
                    "Ds_Amount": "4500",
                    "Ds_MerchantCode": "REDSYS-TYPE-1",
                    "Ds_MerchantParameters": bad_val,
                    "Ds_Signature": "deadbeef",
                }
                res = self.client.post(
                    "/api/v1/pos/webhooks/redsys/",
                    data=json.dumps(payload),
                    content_type="application/json",
                )
                self.assertEqual(res.status_code, 403)

    def test_agora_webhook_prefers_configured_inbound_secret_over_outbound_api_key(self):
        import hashlib
        import hmac
        import json
        from django.test import override_settings
        from pos_integrations.models import POSConnection

        outbound_api_key = "outbound-api-token"
        inbound_wh_secret = "inbound-wh-secret"
        conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name="AGORA",
            merchant_id="AGORA-PRECEDENCE",
            is_active=True,
        )
        conn.api_key = outbound_api_key
        conn.save()

        raw_body = json.dumps(
            {
                "id": "AG-PREC-100",
                "merchant_id": "AGORA-PRECEDENCE",
                "total_con_iva": 20.0,
                "lineas": [{"nombre": "Tapa", "cantidad": 1, "pvp_sin_iva": 18.18, "iva": 10}],
            }
        ).encode("utf-8")
        sig_outbound = hmac.new(outbound_api_key.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        sig_inbound = hmac.new(inbound_wh_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()

        with override_settings(
            USE_SANDBOX_MOCKS=False,
            POS_AGORA_WEBHOOK_SECRET=inbound_wh_secret,
        ):
            res_outbound = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig_outbound,
            )
            self.assertEqual(res_outbound.status_code, 403)

            res_inbound = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig_inbound,
            )
            self.assertEqual(res_inbound.status_code, 200)


class PosterOAuthSecurityTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import cache
        from users.models import CustomUser, Restaurant

        cache.clear()
        self.client = APIClient()
        self.owner_pro = CustomUser.objects.create_user(
            email="poster_pro@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.owner_free = CustomUser.objects.create_user(
            email="poster_free@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_plan="FREE",
        )
        self.restaurant = Restaurant.objects.create(
            name="Resto Poster", owner=self.owner_pro, is_pro=True
        )
        self.staff = CustomUser.objects.create_user(
            email="poster_staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            is_pro=True,
        )
        self.staff.workplaces.add(self.restaurant)

    def test_poster_oauth_init_blocks_staff_and_free_and_generates_state(self):
        from urllib.parse import parse_qs, urlparse
        from django.core.cache import cache
        from django.test import override_settings

        for actor in (self.staff, self.owner_free):
            self.client.force_authenticate(user=actor)
            res = self.client.get("/api/v1/pos/poster/auth/")
            self.assertEqual(res.status_code, 403)

        self.client.force_authenticate(user=self.owner_pro)
        with override_settings(
            POSTER_CLIENT_ID="poster-cid-1",
            POSTER_REDIRECT_URI="https://api.simbionte.net/api/v1/pos/poster/callback/",
        ):
            res_ok = self.client.get("/api/v1/pos/poster/auth/")

        self.assertEqual(res_ok.status_code, 200)
        auth_url = res_ok.json()["auth_url"]
        parsed = urlparse(auth_url)
        qs = parse_qs(parsed.query)
        self.assertIn("state", qs)
        state = qs["state"][0]
        cached = cache.get(f"poster_oauth_state:{state}")
        self.assertEqual(cached["restaurant_id"], self.restaurant.id)
        self.assertEqual(cached["user_id"], self.owner_pro.id)

    def test_poster_callback_allow_any_validates_state_and_blocks_ssrf_account(self):
        from django.core.cache import cache
        from django.test import override_settings
        from pos_integrations.models import POSConnection, PosterIntegration

        # 1. Sin state -> redirect /connect-tpv?error=invalid_state
        with override_settings(FRONTEND_URL="https://app.simbionte.net"):
            res_no_state = self.client.get("/api/v1/pos/poster/callback/?code=c1&account=mi-resto")
            self.assertEqual(res_no_state.status_code, 302)
            self.assertEqual(
                res_no_state["Location"],
                "https://app.simbionte.net/connect-tpv?error=invalid_state",
            )

        # 2. Account SSRF ('evil.com#') -> rechazado antes de requests.post y redirige a /connect-tpv
        cache.set(
            "poster_oauth_state:ssrf-state-token-001",
            {"user_id": self.owner_pro.id, "restaurant_id": self.restaurant.id},
            timeout=600,
        )
        with (
            override_settings(FRONTEND_URL="https://app.simbionte.net"),
            patch("pos_integrations.poster_views.requests.post") as mock_post,
        ):
            res_ssrf = self.client.get(
                "/api/v1/pos/poster/callback/?code=c1&account=evil.com%23&state=ssrf-state-token-001"
            )
            self.assertEqual(res_ssrf.status_code, 302)
            self.assertEqual(
                res_ssrf["Location"],
                "https://app.simbionte.net/connect-tpv?error=invalid_account",
            )
            self.assertFalse(mock_post.called)

        # 3. Callback sin JWT auth con state válido -> éxito, /connect-tpv y sync POSConnection
        cache.set(
            "poster_oauth_state:valid-state-token-123",
            {"user_id": self.owner_pro.id, "restaurant_id": self.restaurant.id},
            timeout=600,
        )
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"access_token": "poster-secret-at-999"}
        mock_resp.raise_for_status.return_value = None

        with (
            override_settings(
                FRONTEND_URL="https://app.simbionte.net",
                POSTER_CLIENT_ID="cid",
                POSTER_CLIENT_SECRET="csec",
            ),
            patch("pos_integrations.poster_views.requests.post", return_value=mock_resp) as mock_post,
        ):
            res_ok = self.client.get(
                "/api/v1/pos/poster/callback/?code=auth-code-ok&account=mi-bistro-1&state=valid-state-token-123"
            )
            self.assertEqual(res_ok.status_code, 302)
            self.assertEqual(
                res_ok["Location"],
                "https://app.simbionte.net/connect-tpv?status=success&provider=poster",
            )
            mock_post.assert_called_once()
            self.assertEqual(
                mock_post.call_args.args[0],
                "https://mi-bistro-1.joinposter.com/api/auth/access_token",
            )

        integration = PosterIntegration.objects.get(tenant=self.restaurant)
        self.assertEqual(integration.poster_account_name, "mi-bistro-1")
        self.assertEqual(integration.access_token, "poster-secret-at-999")
        self.assertTrue(integration.is_active)
        self.assertIsNone(cache.get("poster_oauth_state:valid-state-token-123"))

        conn = POSConnection.objects.get(
            user=self.owner_pro,
            provider_name=POSConnection.Provider.POSTER,
        )
        self.assertTrue(conn.is_active)
        self.assertEqual(conn.merchant_id, "mi-bistro-1")
        self.assertEqual(conn.sync_status, POSConnection.SyncStatus.COMPLETED)
        self.assertEqual(conn.access_token, "poster-secret-at-999")

        # 4. Desconectar POSConnection de POSTER desactiva también PosterIntegration
        self.client.force_authenticate(user=self.owner_pro)
        res_del = self.client.delete(f"/api/v1/pos/disconnect/{conn.id}/")
        self.assertEqual(res_del.status_code, 200)
        conn.refresh_from_db()
        integration.refresh_from_db()
        self.assertFalse(conn.is_active)
        self.assertFalse(integration.is_active)


class Tier1POSCacheResilienceTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import caches

        from users.models import CustomUser, Restaurant
        from users.throttling import _local_emergency_cache

        caches["default"].clear()
        caches["throttle_fallback"].clear()
        _local_emergency_cache.clear()

        self.client = APIClient()
        self.owner_pro = CustomUser.objects.create_user(
            email="tier1_pos_pro@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant = Restaurant.objects.create(
            name="Resto Poster Tier1",
            owner=self.owner_pro,
            is_pro=True,
        )

    def tearDown(self):
        from django.core.cache import caches

        from users.throttling import _local_emergency_cache

        caches["default"].clear()
        caches["throttle_fallback"].clear()
        _local_emergency_cache.clear()
        super().tearDown()

    def test_webhook_rate_throttle_inherits_resilient_anon_and_enforces_fallback_on_redis_error(self):
        from django.core.cache import caches
        from redis.exceptions import ConnectionError as RedisConnectionError

        from pos_integrations.views import WebhookRateThrottle
        from users.throttling import ResilientAnonRateThrottle

        self.assertTrue(issubclass(WebhookRateThrottle, ResilientAnonRateThrottle))
        self.assertEqual(WebhookRateThrottle.scope, "pos_webhook")

        default_cache = caches["default"]
        with (
            patch.dict(WebhookRateThrottle.THROTTLE_RATES, {"pos_webhook": "2/min"}),
            patch.object(
                default_cache,
                "get",
                side_effect=RedisConnectionError("Redis primary down (get)"),
            ),
            patch.object(
                default_cache,
                "set",
                side_effect=RedisConnectionError("Redis primary down (set)"),
            ),
        ):
            res1 = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data={"merchant_id": "UNKNOWN-TIER1", "id": "T-1"},
                format="json",
            )
            res2 = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data={"merchant_id": "UNKNOWN-TIER1", "id": "T-2"},
                format="json",
            )
            res3 = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data={"merchant_id": "UNKNOWN-TIER1", "id": "T-3"},
                format="json",
            )

        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res3.status_code, 429)

    def test_poster_oauth_init_and_callback_fail_closed_when_cache_raises_redis_error(self):
        from django.core.cache import cache
        from django.test import override_settings
        from redis.exceptions import ConnectionError as RedisConnectionError

        from pos_integrations.models import POSConnection, PosterIntegration

        # 1. PosterOAuthInitView -> HTTP 503 cuando cache.set falla
        self.client.force_authenticate(user=self.owner_pro)
        with (
            override_settings(
                POSTER_CLIENT_ID="poster-cid-tier1",
                POSTER_REDIRECT_URI="https://api.simbionte.net/api/v1/pos/poster/callback/",
            ),
            patch(
                "pos_integrations.poster_views.cache.set",
                side_effect=RedisConnectionError("Redis down on init"),
            ),
        ):
            res_init = self.client.get("/api/v1/pos/poster/auth/")

        self.assertEqual(res_init.status_code, 503)
        self.assertNotIn("auth_url", res_init.json())

        # 2. PosterOAuthCallbackView -> redirect ?error=cache_unavailable sin llamar HTTP externo ni crear registros
        self.client.force_authenticate(user=None)
        for failing_op in ("add", "get", "delete"):
            cache.clear()
            if failing_op != "get":
                cache.set(
                    "poster_oauth_state:tier1-state-token-001",
                    {"user_id": self.owner_pro.id, "restaurant_id": self.restaurant.id},
                    timeout=600,
                )
            with (
                override_settings(FRONTEND_URL="https://app.simbionte.net"),
                patch(
                    f"pos_integrations.poster_views.cache.{failing_op}",
                    side_effect=RedisConnectionError(f"Redis down on {failing_op}"),
                ),
                patch("pos_integrations.poster_views.requests.post") as mock_post,
            ):
                res_cb = self.client.get(
                    "/api/v1/pos/poster/callback/?code=auth-code&account=mi-resto&state=tier1-state-token-001"
                )
            self.assertEqual(res_cb.status_code, 302)
            self.assertEqual(
                res_cb["Location"],
                "https://app.simbionte.net/connect-tpv?error=cache_unavailable",
                msg=f"Expected cache_unavailable redirect when cache.{failing_op} fails",
            )
            mock_post.assert_not_called()

        self.assertEqual(PosterIntegration.objects.count(), 0)
        self.assertEqual(POSConnection.objects.count(), 0)

    def test_poster_callback_rejects_malformed_state_before_cache_and_never_logs_state_or_breaks_tenant_binding(self):
        from urllib.parse import quote

        from django.core.cache import cache
        from django.test import override_settings
        from redis.exceptions import ConnectionError as RedisConnectionError

        from users.models import CustomUser

        # a) state malformado/corto/con salto de línea/excedido -> rechazado sin tocar caché
        for bad_state in ("abc", "invalid\nstate", "x" * 129, "valid-state-with-spaces "):
            with (
                override_settings(FRONTEND_URL="https://app.simbionte.net"),
                patch("pos_integrations.poster_views.cache") as mock_cache,
            ):
                res = self.client.get(
                    f"/api/v1/pos/poster/callback/?code=c1&account=mi-resto&state={quote(bad_state, safe='')}"
                )
            self.assertEqual(res.status_code, 302)
            self.assertEqual(
                res["Location"],
                "https://app.simbionte.net/connect-tpv?error=invalid_state",
            )
            mock_cache.add.assert_not_called()
            mock_cache.get.assert_not_called()

        # b) Si cache.delete(lock_key) falla con RedisError, el warning NO incluye el parámetro state
        secret_state = "secret-callback-state-999"
        cache.clear()
        with (
            override_settings(FRONTEND_URL="https://app.simbionte.net"),
            patch(
                "pos_integrations.poster_views.cache.delete",
                side_effect=RedisConnectionError("Redis down releasing lock"),
            ),
            self.assertLogs("pos_integrations.poster_views", level="WARNING") as warn_logs,
        ):
            res_lock_fail = self.client.get(
                f"/api/v1/pos/poster/callback/?code=c1&account=mi-resto&state={secret_state}"
            )
        self.assertEqual(res_lock_fail.status_code, 302)
        self.assertEqual(
            res_lock_fail["Location"],
            "https://app.simbionte.net/connect-tpv?error=invalid_state",
        )
        merged_warnings = "\n".join(warn_logs.output)
        self.assertNotIn(secret_state, merged_warnings)
        self.assertNotIn("poster_oauth_state:", merged_warnings)

        # c) Tenant/owner binding: user_id distinto al owner real del restaurante -> ?error=no_tenant
        other_user = CustomUser.objects.create_user(
            email="other_poster_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        tenant_mismatch_state = "mismatch-owner-state-001"
        cache.set(
            f"poster_oauth_state:{tenant_mismatch_state}",
            {"user_id": other_user.id, "restaurant_id": self.restaurant.id},
            timeout=600,
        )
        with (
            override_settings(FRONTEND_URL="https://app.simbionte.net"),
            patch("pos_integrations.poster_views.requests.post") as mock_post,
        ):
            res_mismatch = self.client.get(
                f"/api/v1/pos/poster/callback/?code=c1&account=mi-resto&state={tenant_mismatch_state}"
            )
        self.assertEqual(res_mismatch.status_code, 302)
        self.assertEqual(
            res_mismatch["Location"],
            "https://app.simbionte.net/connect-tpv?error=no_tenant",
        )
        mock_post.assert_not_called()


class PosterClientAndUnifiedPOSQueryTests(TestCase):
    """Tests TDD para PosterClient y UnifiedPOSQueryService (sin doble conteo y multi-tenant)."""

    def setUp(self):
        from users.models import CustomUser, Restaurant

        self.owner_a = CustomUser.objects.create_user(
            email="poster_unified_a@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        self.restaurant_a = Restaurant.objects.create(
            name="Resto Unified A", owner=self.owner_a, is_pro=True
        )
        self.owner_b = CustomUser.objects.create_user(
            email="poster_unified_b@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        self.restaurant_b = Restaurant.objects.create(
            name="Resto Unified B", owner=self.owner_b, is_pro=True
        )

    def test_poster_client_authenticate_fetch_and_normalize_webhook(self):
        from django.test import override_settings
        from pos_integrations.models import POSConnection
        from pos_integrations.services import POSClientFactory, PosterClient

        conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.POSTER,
            merchant_id="mi-bistro-poster",
            is_active=True,
        )
        conn.access_token = "poster-oauth-token-123"
        conn.save()

        client = POSClientFactory.get_client(conn)
        self.assertIsInstance(client, PosterClient)

        with override_settings(USE_MOCK_POS_DATA=True):
            self.assertTrue(client.authenticate())
            sales = client.fetch_daily_sales()
            self.assertEqual(len(sales), 1)
            self.assertIn("POSTER-MOCK-", sales[0]["ticket_number"])
            self.assertGreater(sales[0]["total"], 0)

        # Ignora eventos no cerrados
        self.assertIsNone(
            client.normalize_webhook_payload({"object_id": "99", "action": "opened", "sum": 15.0})
        )

        # Normaliza webhook cerrado con cálculo de IVA
        normalized = client.normalize_webhook_payload(
            {
                "account": "mi-bistro-poster",
                "object_id": "POSTER-777",
                "action": "closed",
                "sum": 55.00,
                "payed_type": "Card",
            }
        )
        self.assertIsNotNone(normalized)
        assert normalized is not None
        self.assertEqual(normalized["ticket_number"], "POSTER-777")
        self.assertAlmostEqual(normalized["total"], 55.00, places=2)
        self.assertAlmostEqual(normalized["total_tax"], 5.00, places=2)
        self.assertEqual(len(normalized["line_items"]), 1)

        # Modo real con requests mockeado
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {"response": {"company_name": "Bistro"}}
        with (
            override_settings(USE_MOCK_POS_DATA=False),
            patch("pos_integrations.services.requests.get", return_value=mock_resp) as mock_get,
        ):
            self.assertTrue(client.authenticate())
            self.assertIn("mi-bistro-poster.joinposter.com/api/settings.getAllSettings", mock_get.call_args.args[0])

    def test_poster_client_sanitizes_access_token_on_http_and_network_errors(self):
        import requests as req_lib
        from django.test import override_settings
        from pos_integrations.models import POSConnection
        from pos_integrations.services import PosterClient

        secret_token = "poster-super-secret-oauth-token-987654"
        conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.POSTER,
            merchant_id="mi-bistro-poster",
            is_active=True,
        )
        conn.access_token = secret_token
        conn.save()
        client = PosterClient(conn)

        # 1. Simular HTTPError (401 / 500) con URL que contiene ?token=<SECRET>
        for status_code in (401, 500):
            fake_req = req_lib.Request(
                "GET",
                f"https://mi-bistro-poster.joinposter.com/api/settings.getAllSettings?token={secret_token}",
            ).prepare()
            fake_resp = req_lib.Response()
            fake_resp.status_code = status_code
            fake_resp.url = fake_req.url or ""
            http_err = req_lib.exceptions.HTTPError(
                f"{status_code} Client/Server Error for url: https://mi-bistro-poster.joinposter.com/api/settings.getAllSettings?token={secret_token}",
                response=fake_resp,
                request=fake_req,
            )
            mock_resp = MagicMock()
            mock_resp.raise_for_status.side_effect = http_err

            with (
                override_settings(USE_MOCK_POS_DATA=False),
                patch("pos_integrations.services.requests.get", return_value=mock_resp),
            ):
                with self.assertRaises(req_lib.exceptions.HTTPError) as ctx:
                    client.authenticate()

            exc = ctx.exception
            self.assertNotIn(secret_token, str(exc))
            self.assertNotIn("token=", str(exc))
            self.assertIn(str(status_code), str(exc))
            self.assertIsNone(exc.__cause__)
            self.assertIsNone(exc.__context__)
            self.assertIsNone(getattr(exc, "response", None))
            self.assertIsNone(getattr(exc, "request", None))

        # 2. Simular RequestException (ej. ConnectionError / Timeout) con token en el mensaje original
        net_err = req_lib.exceptions.ConnectionError(
            f"HTTPSConnectionPool: Max retries exceeded with url: /api/dash.getTransactions?token={secret_token}"
        )
        with (
            override_settings(USE_MOCK_POS_DATA=False),
            patch("pos_integrations.services.requests.get", side_effect=net_err),
        ):
            with self.assertRaises(req_lib.exceptions.RequestException) as ctx_net:
                client.fetch_daily_sales()

        exc_net = ctx_net.exception
        self.assertNotIn(secret_token, str(exc_net))
        self.assertNotIn("token=", str(exc_net))
        self.assertIsNone(exc_net.__cause__)
        self.assertIsNone(exc_net.__context__)

    def test_unified_query_and_reconciliation_prevents_double_counting_and_isolates_tenants(self):
        from decimal import Decimal
        from django.utils import timezone
        from ai_core.services.metrics_service import MetricsService
        from pos_integrations.models import POSConnection, POSReceipt, POSSaleRecord, PosterIntegration
        from pos_integrations.services import UnifiedPOSQueryService

        now = timezone.now()

        # Venta Ágora en POSSaleRecord para Restaurante A: 110 bruto (100 neto + 10 IVA)
        agora_conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.AGORA,
            merchant_id="AGORA-A",
            is_active=True,
        )
        POSSaleRecord.objects.create(
            connection=agora_conn,
            ticket_number="AG-1",
            fecha=now,
            total=Decimal("110.00"),
            total_tax=Decimal("10.00"),
            line_items=[{"nombre": "Plato A", "cantidad": 1, "precio_unitario": 100.0, "iva_percentage": 10, "tax_amount": 10.0}],
        )

        # Conexión Poster + integración para Restaurante A
        PosterIntegration.objects.create(
            tenant=self.restaurant_a,
            poster_account_name="resto-a-poster",
            is_active=True,
        )
        poster_conn_a = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.POSTER,
            merchant_id="resto-a-poster",
            is_active=True,
        )

        # Ticket Poster "PST-DUP" ya presente en POSSaleRecord Y también en POSReceipt (no debe duplicarse!)
        POSSaleRecord.objects.create(
            connection=poster_conn_a,
            ticket_number="PST-DUP",
            fecha=now,
            total=Decimal("55.00"),
            total_tax=Decimal("5.00"),
            line_items=[],
        )
        POSReceipt.objects.create(
            tenant=self.restaurant_a,
            poster_transaction_id="PST-DUP",
            total_amount=Decimal("55.00"),
            payment_method="Card",
            closed_at=now,
            raw_payload={"object_id": "PST-DUP", "action": "closed", "sum": 55.00},
            is_reconciled=False,
        )

        # Ticket Poster "PST-NEW" solo en POSReceipt (no conciliado aún): 220 bruto (200 neto + 20 IVA)
        POSReceipt.objects.create(
            tenant=self.restaurant_a,
            poster_transaction_id="PST-NEW",
            total_amount=Decimal("220.00"),
            payment_method="Cash",
            closed_at=now,
            raw_payload={"object_id": "PST-NEW", "action": "closed", "sum": 220.00},
            is_reconciled=False,
        )

        # Datos de Restaurante B (NUNCA deben mezclarse en A)
        poster_conn_b = POSConnection.objects.create(
            user=self.owner_b,
            provider_name=POSConnection.Provider.POSTER,
            merchant_id="resto-b-poster",
            is_active=True,
        )
        POSSaleRecord.objects.create(
            connection=poster_conn_b,
            ticket_number="B-SALE-1",
            fecha=now,
            total=Decimal("999.00"),
            total_tax=Decimal("90.00"),
        )
        POSReceipt.objects.create(
            tenant=self.restaurant_b,
            poster_transaction_id="B-REC-1",
            total_amount=Decimal("888.00"),
            payment_method="Card",
            closed_at=now,
            raw_payload={"object_id": "B-REC-1", "action": "closed", "sum": 888.00},
            is_reconciled=False,
        )

        # 1. Antes de reconciliar: suma unificada = 110 + 55 + 220 = 385 bruto, 35 IVA, 350 neto, 3 tickets
        summary_before = UnifiedPOSQueryService.get_sales_summary(self.restaurant_a)
        self.assertEqual(summary_before["gross_total"], Decimal("385.00"))
        self.assertEqual(summary_before["tax_total"], Decimal("35.00"))
        self.assertEqual(summary_before["net_total"], Decimal("350.00"))
        self.assertEqual(summary_before["ticket_count"], 3)
        self.assertEqual(summary_before["sale_records_count"], 2)
        self.assertEqual(summary_before["unreconciled_receipts_count"], 1)

        # MetricsService también refleja los 350.00€ netos hoy sin duplicar PST-DUP ni filtrar datos de B
        metrics_before = MetricsService.get_dashboard_metrics(self.restaurant_a)
        self.assertEqual(metrics_before["pos_sales_today"], 350.00)

        # 2. Ejecutar reconciliación
        rec_stats = UnifiedPOSQueryService.reconcile_poster_receipts(self.restaurant_a)
        self.assertEqual(rec_stats["reconciled_count"], 2)
        self.assertEqual(rec_stats["created_sale_records"], 1)
        self.assertEqual(rec_stats["skipped_existing"], 1)

        # Ambos POSReceipt de A quedan marcados is_reconciled=True; el de B sigue False
        self.assertEqual(POSReceipt.objects.filter(tenant=self.restaurant_a, is_reconciled=False).count(), 0)
        self.assertEqual(POSReceipt.objects.filter(tenant=self.restaurant_b, is_reconciled=False).count(), 1)

        # 3. Después de reconciliar: los totales unificados son idénticos (cero doble conteo)
        summary_after = UnifiedPOSQueryService.get_sales_summary(self.restaurant_a)
        self.assertEqual(summary_after["gross_total"], Decimal("385.00"))
        self.assertEqual(summary_after["tax_total"], Decimal("35.00"))
        self.assertEqual(summary_after["net_total"], Decimal("350.00"))
        self.assertEqual(summary_after["ticket_count"], 3)
        self.assertEqual(summary_after["sale_records_count"], 3)
        self.assertEqual(summary_after["unreconciled_receipts_count"], 0)

        tickets = UnifiedPOSQueryService.get_unified_tickets(self.restaurant_a)
        ticket_nums = {t["ticket_number"] for t in tickets}
        self.assertEqual(ticket_nums, {"AG-1", "PST-DUP", "PST-NEW"})
        self.assertNotIn("B-SALE-1", ticket_nums)
        self.assertNotIn("B-REC-1", ticket_nums)

    def test_pos_connect_duplicate_merchant_id_conflict_and_disconnect_scrubs_secrets(self):
        from rest_framework.test import APIClient

        from pos_integrations.models import POSConnection
        from users.models import CustomUser, Restaurant

        api_client = APIClient()
        other_owner = CustomUser.objects.create_user(
            email="pos_other_conflict@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
        )
        Restaurant.objects.create(name="Resto Conflict B", owner=other_owner, is_pro=True)

        conn_a = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.GENERIC,
            merchant_id="MERCH-UNIQ-1",
            is_active=True,
        )
        conn_a.api_key = "secret-api-key"
        conn_a.access_token = "secret-access-token"
        conn_a.save()

        api_client.force_authenticate(user=other_owner)
        res_conflict = api_client.post(
            "/api/v1/pos/connect/",
            data={"provider_name": POSConnection.Provider.GENERIC, "merchant_id": "MERCH-UNIQ-1", "api_key": "k"},
            format="json",
        )
        self.assertEqual(res_conflict.status_code, 409)

        # Desconectar debe desactivar y purgar secretos cifrados
        api_client.force_authenticate(user=self.owner_a)
        res_disc = api_client.delete(f"/api/v1/pos/disconnect/{conn_a.id}/")
        self.assertEqual(res_disc.status_code, 200)
        conn_a.refresh_from_db()
        self.assertFalse(conn_a.is_active)
        self.assertEqual(conn_a._api_key, "")
        self.assertEqual(conn_a._access_token, "")
        self.assertEqual(conn_a._refresh_token, "")

        # Tras desconectar, otra cuenta ya puede usar el mismo merchant_id
        api_client.force_authenticate(user=other_owner)
        with patch("utils.helpers.safe_celery_delay", return_value=(None, True)):
            res_ok = api_client.post(
                "/api/v1/pos/connect/",
                data={"provider_name": POSConnection.Provider.GENERIC, "merchant_id": "MERCH-UNIQ-1", "api_key": "k"},
                format="json",
            )
        self.assertEqual(res_ok.status_code, 202)

    def test_pos_webhook_fails_closed_on_multiple_active_merchants(self):
        from pos_integrations.models import POSConnection

        with patch(
            "pos_integrations.views.POSConnection.objects.select_related"
        ) as mock_qs:
            mock_qs.return_value.get.side_effect = POSConnection.MultipleObjectsReturned("ambiguous")
            res = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data={"merchant_id": "AMBIG-1", "id": "T-1"},
                format="json",
            )
        self.assertEqual(res.status_code, 409)


class POSHardeningTrackB2Tests(TestCase):
    """Tests TDD de endurecimiento Track B2 para pos_integrations."""

    client: APIClient

    def setUp(self):
        from django.core.cache import cache
        from users.models import CustomUser, Restaurant

        cache.clear()
        self.client = APIClient()
        self.owner_pro = CustomUser.objects.create_user(
            email="b2_pos_pro@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
        )
        self.restaurant = Restaurant.objects.create(
            name="Resto B2", owner=self.owner_pro, is_pro=True
        )

    def test_validate_ssrf_safe_url_blocks_ipv6_loopback_and_ipv4_mapped(self):
        import socket
        from rest_framework.exceptions import ValidationError
        from pos_integrations.serializers import validate_ssrf_safe_url

        for family, bad_ip in (
            (socket.AF_INET, "127.0.0.1"),
            (socket.AF_INET, "169.254.169.254"),
            (socket.AF_INET6, "::1"),
            (socket.AF_INET6, "::ffff:127.0.0.1"),
            (socket.AF_INET6, "::ffff:169.254.169.254"),
        ):
            fake_addr = [(family, socket.SOCK_STREAM, 6, "", (bad_ip, 0))]
            with (
                patch("socket.getaddrinfo", return_value=fake_addr),
                self.assertRaises(ValidationError, msg=bad_ip),
            ):
                validate_ssrf_safe_url("https://evil.simbionte.test/api")

    def test_generic_and_square_null_guards_and_allow_redirects_false(self):
        from django.test import override_settings
        from pos_integrations.services import AgoraClient, GenericPOSClient, SquareClient

        conn = MagicMock()
        conn.id = 99
        conn.api_key = "agora-key"
        conn.api_url = "https://api.agorapos.com/v1"
        conn.access_token = "sq-token"

        generic = GenericPOSClient(conn)
        norm_g = generic.normalize_webhook_payload(
            {"id": "GEN-1", "total": 110.0, "total_tax": None, "line_items": None}
        )
        self.assertIsNotNone(norm_g)
        assert norm_g is not None
        self.assertAlmostEqual(norm_g["total_tax"], 10.0, places=2)
        self.assertAlmostEqual(norm_g["line_items"][0]["precio_unitario"], 100.0, places=2)

        sq = SquareClient(conn)
        self.assertIsNone(sq.normalize_webhook_payload({"data": None}))
        norm_sq = sq.normalize_webhook_payload(
            {
                "data": {
                    "object": {
                        "order": {
                            "id": "SQ-NULL-1",
                            "total_money": None,
                            "total_tax_money": None,
                            "line_items": [
                                {"name": "Agua", "quantity": "1", "base_price_money": None, "applied_taxes": None}
                            ],
                        }
                    }
                }
            }
        )
        self.assertIsNotNone(norm_sq)
        assert norm_sq is not None
        self.assertEqual(norm_sq["total"], 0.0)

        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {"merchant": []}
        with (
            override_settings(USE_MOCK_POS_DATA=False),
            patch("pos_integrations.services.requests.get", return_value=mock_resp) as mock_get,
        ):
            with self.assertRaises(ConnectionError):
                sq.authenticate()
            self.assertIs(mock_get.call_args.kwargs.get("allow_redirects"), False)

            mock_resp.json.return_value = {"ok": True}
            AgoraClient(conn).authenticate()
            self.assertIs(mock_get.call_args.kwargs.get("allow_redirects"), False)

    def test_poster_oauth_callback_checks_plan_and_merchant_conflict_and_disables_redirects(self):
        from django.core.cache import cache
        from django.test import override_settings
        from pos_integrations.models import POSConnection
        from users.models import CustomUser, Restaurant

        free_owner = CustomUser.objects.create_user(
            email="poster_free_b2@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
        )
        free_rest = Restaurant.objects.create(name="Free Resto", owner=free_owner, is_pro=False)
        cache.set(
            "poster_oauth_state:free-plan-state-001",
            {"user_id": free_owner.id, "restaurant_id": free_rest.id},
            timeout=600,
        )
        with (
            override_settings(FRONTEND_URL="https://app.simbionte.net"),
            patch("pos_integrations.poster_views.requests.post") as mock_post,
        ):
            res_free = self.client.get(
                "/api/v1/pos/poster/callback/?code=c1&account=free-acc&state=free-plan-state-001"
            )
        self.assertEqual(res_free.status_code, 302)
        self.assertEqual(
            res_free["Location"], "https://app.simbionte.net/connect-tpv?error=plan_required"
        )
        mock_post.assert_not_called()

        # Conflicto de merchant_id con otra cuenta activa
        POSConnection.objects.create(
            user=self.owner_pro,
            provider_name=POSConnection.Provider.POSTER,
            merchant_id="taken-poster",
            is_active=True,
        )
        other_pro = CustomUser.objects.create_user(
            email="poster_other_pro@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
        )
        other_rest = Restaurant.objects.create(name="Other Pro", owner=other_pro, is_pro=True)
        cache.set(
            "poster_oauth_state:conflict-state-001",
            {"user_id": other_pro.id, "restaurant_id": other_rest.id},
            timeout=600,
        )
        with (
            override_settings(
                FRONTEND_URL="https://app.simbionte.net",
                POSTER_CLIENT_ID="cid",
                POSTER_CLIENT_SECRET="csec",
            ),
            patch("pos_integrations.poster_views.requests.post") as mock_post,
        ):
            res_conflict = self.client.get(
                "/api/v1/pos/poster/callback/?code=c1&account=taken-poster&state=conflict-state-001"
            )
        self.assertEqual(res_conflict.status_code, 302)
        self.assertEqual(
            res_conflict["Location"],
            "https://app.simbionte.net/connect-tpv?error=merchant_conflict",
        )
        mock_post.assert_not_called()

    def test_pos_connect_preserves_api_url_and_clears_last_sync_on_reactivation(self):
        import socket
        from django.utils import timezone
        from pos_integrations.models import POSConnection

        conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name=POSConnection.Provider.AGORA,
            merchant_id="AG-REACT-1",
            api_url="https://api.agorapos.com/v1/original",
            is_active=False,
            last_sync=timezone.now(),
        )
        self.client.force_authenticate(user=self.owner_pro)
        fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        with (
            patch("socket.getaddrinfo", return_value=fake_addr),
            patch("utils.helpers.safe_celery_delay", return_value=(None, True)),
        ):
            res = self.client.post(
                "/api/v1/pos/connect/",
                data={
                    "provider_name": POSConnection.Provider.AGORA,
                    "api_key": "new-agora-key",
                    "api_url": "https://api.agorapos.com/v1/original",
                },
                format="json",
            )
        self.assertEqual(res.status_code, 202)
        conn.refresh_from_db()
        self.assertTrue(conn.is_active)
        self.assertIsNone(conn.last_sync)

    def test_pos_webhook_crypto_error_poster_secret_anti_replay_and_ip_extractor(self):
        import hashlib
        import hmac
        import json
        import time
        from django.test import override_settings
        from pos_integrations.models import POSConnection, PosterIntegration
        from pos_integrations.views import POSWebhookView
        from utils.crypto import CryptoDecryptionError

        # 1. Extractor IP seguro con NUM_PROXIES
        req = MagicMock()
        req.META = {
            "HTTP_X_FORWARDED_FOR": "1.2.3.4, 198.51.100.10",
            "REMOTE_ADDR": "10.0.0.1",
        }
        with override_settings(REST_FRAMEWORK={"NUM_PROXIES": 0}):
            self.assertEqual(POSWebhookView._get_client_ip(req), "10.0.0.1")
        with override_settings(REST_FRAMEWORK={"NUM_PROXIES": 1}):
            self.assertEqual(POSWebhookView._get_client_ip(req), "198.51.100.10")

        # 2. PosterIntegration.webhook_secret + timestamp/anti-replay + CryptoDecryptionError -> 403
        PosterIntegration.objects.create(
            tenant=self.restaurant,
            poster_account_name="b2-poster",
            is_active=True,
        )
        integ = PosterIntegration.objects.get(tenant=self.restaurant)
        integ.webhook_secret = "poster-wh-secret-b2"
        integ.save()

        POSConnection.objects.create(
            user=self.owner_pro,
            provider_name=POSConnection.Provider.POSTER,
            merchant_id="b2-poster",
            is_active=True,
        )

        body_bytes = json.dumps(
            {"account": "b2-poster", "object_id": "PST-B2-1", "action": "closed", "sum": 33.0}
        ).encode("utf-8")
        sig = hmac.new(b"poster-wh-secret-b2", body_bytes, hashlib.sha256).hexdigest()
        now_ts = str(int(time.time()))

        with override_settings(USE_SANDBOX_MOCKS=False, POS_POSTER_WEBHOOK_SECRET=""):
            ok_res = self.client.post(
                "/api/v1/pos/webhooks/poster/",
                data=body_bytes,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
                HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
                HTTP_X_WEBHOOK_EVENT_ID="evt-poster-001",
            )
            self.assertEqual(ok_res.status_code, 200)

            # Replay mismo event_id -> 403
            replay_res = self.client.post(
                "/api/v1/pos/webhooks/poster/",
                data=body_bytes,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
                HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
                HTTP_X_WEBHOOK_EVENT_ID="evt-poster-001",
            )
            self.assertEqual(replay_res.status_code, 403)

            # CryptoDecryptionError -> 403 sin crash 500
            with patch.object(
                PosterIntegration,
                "webhook_secret",
                new_callable=property,
                fget=lambda _self: (_ for _ in ()).throw(CryptoDecryptionError("bad key")),
            ):
                err_res = self.client.post(
                    "/api/v1/pos/webhooks/poster/",
                    data=body_bytes,
                    content_type="application/json",
                    HTTP_X_SIGNATURE=sig,
                )
            self.assertEqual(err_res.status_code, 403)

    def test_pos_tasks_inactive_non_retryable_failed_and_poster_not_implemented(self):
        from pos_integrations.models import POSConnection, PosterIntegration
        from pos_integrations.tasks import (
            sync_historical_pos_data,
            sync_poster_catalog_and_wastes,
        )

        inactive_conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name=POSConnection.Provider.GENERIC,
            merchant_id="INACT-1",
            is_active=False,
        )
        res_inact = sync_historical_pos_data(inactive_conn.id)
        self.assertEqual(res_inact["status"], "skipped")

        active_conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name=POSConnection.Provider.AGORA,
            merchant_id="ACT-FAIL-1",
            is_active=True,
        )
        with (
            patch(
                "pos_integrations.services.POSClientFactory.get_client",
                side_effect=ValueError("non-retryable"),
            ),
            self.assertRaises(ValueError),
        ):
            sync_historical_pos_data(active_conn.id)
        active_conn.refresh_from_db()
        self.assertEqual(active_conn.sync_status, POSConnection.SyncStatus.FAILED)

        PosterIntegration.objects.create(
            tenant=self.restaurant,
            poster_account_name="b2-beat",
            is_active=True,
        )
        with self.assertLogs("pos_integrations.tasks", level="WARNING"):
            beat_res = sync_poster_catalog_and_wastes()
        self.assertEqual(beat_res["status"], "not_implemented")

    def test_pos_webhook_invalid_hmac_does_not_poison_replay_cache(self):
        import hashlib
        import hmac
        import json

        from django.test import override_settings
        from pos_integrations.models import POSConnection

        conn = POSConnection.objects.create(
            user=self.owner_pro,
            provider_name=POSConnection.Provider.AGORA,
            merchant_id="b2-poison-agora",
            is_active=True,
        )
        conn.api_key = "agora-poison-secret"
        conn.save()

        body_bytes = json.dumps(
            {
                "merchant_id": "b2-poison-agora",
                "id": "AG-POISON-1",
                "total_con_iva": 44.0,
                "lineas": [{"nombre": "Tapa", "cantidad": 1, "pvp_sin_iva": 40.0, "iva": 10}],
            }
        ).encode("utf-8")
        valid_sig = hmac.new(b"agora-poison-secret", body_bytes, hashlib.sha256).hexdigest()

        with override_settings(USE_SANDBOX_MOCKS=False, POS_AGORA_WEBHOOK_SECRET=""):
            # 1. Ataque pre-auth con firma HMAC inválida y event_id -> 403 sin envenenar caché
            forged_res = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data=body_bytes,
                content_type="application/json",
                HTTP_X_SIGNATURE="0" * 64,
                HTTP_X_WEBHOOK_EVENT_ID="evt-poison-1",
            )
            self.assertEqual(forged_res.status_code, 403)

            # 2. Webhook legítimo con firma válida y el mismo event_id -> 200
            legit_res = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data=body_bytes,
                content_type="application/json",
                HTTP_X_SIGNATURE=valid_sig,
                HTTP_X_WEBHOOK_EVENT_ID="evt-poison-1",
            )
            self.assertEqual(legit_res.status_code, 200)

            # 3. Replay legítimo con firma válida y mismo event_id -> 403
            replay_res = self.client.post(
                "/api/v1/pos/webhooks/agora/",
                data=body_bytes,
                content_type="application/json",
                HTTP_X_SIGNATURE=valid_sig,
                HTTP_X_WEBHOOK_EVENT_ID="evt-poison-1",
            )
            self.assertEqual(replay_res.status_code, 403)






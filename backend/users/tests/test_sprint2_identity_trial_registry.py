"""
users/tests/test_sprint2_identity_trial_registry.py
---------------------------------------------------
Suite TDD para Fase 2.1 del Sprint 2 (Opción B Diferenciada):
  - [S2-F1-01] SubscriptionStatus, trial_ends_at, TrialRegistry inmutable.
  - [S2-F1-02] Validador oficial NIF/CIF/NIE, phone E.164 único y bloqueo de
               mutación de CIF tras facturación o inicio de trial/suscripción.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib import admin
from django.core.cache import cache, caches
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from finance.models import Invoice
from users.admin import CustomUserAdmin, TrialRegistryAdmin
from users.models import (
    CustomUser,
    GuaranteeRefundRegistry,
    Restaurant,
    TrialRegistry,
    TrialRegistryImmutabilityError,
    TrialRegistryQuerySet,
)
from users.serializers import (
    AdminRestaurantSerializer,
    RegisterSerializer,
    UserSerializer,
)
from users.validators import normalize_spanish_tax_id, validate_spanish_tax_id
from utils.m2m_hmac import normalize_e164_phone


class SpanishTaxIdValidatorTests(TestCase):
    """Pruebas unitarias del validador oficial AEAT para NIF/DNI, NIE y CIF."""

    def test_normalize_spanish_tax_id_strips_spaces_hyphens_and_uppercases(self) -> None:
        self.assertEqual(normalize_spanish_tax_id(" b-1234 5674 "), "B12345674")
        self.assertEqual(normalize_spanish_tax_id("x-1234567-l"), "X1234567L")

    def test_valid_dni_and_nie_pass_and_normalize(self) -> None:
        self.assertEqual(validate_spanish_tax_id("12345678z"), "12345678Z")
        self.assertEqual(validate_spanish_tax_id(" 12345678-Z "), "12345678Z")
        self.assertEqual(validate_spanish_tax_id("x1234567l"), "X1234567L")
        self.assertEqual(validate_spanish_tax_id("Y-1234567-X"), "Y1234567X")
        self.assertEqual(validate_spanish_tax_id("Z1234567R"), "Z1234567R")

    def test_invalid_dni_and_nie_raise_validation_error(self) -> None:
        for invalid in ("12345678A", "1234567Z", "X1234567A", "T1234567L", "", "   "):
            with self.assertRaises(ValidationError, msg=f"Debió fallar: {invalid!r}"):
                validate_spanish_tax_id(invalid)

    def test_valid_cif_rules_by_entity_type(self) -> None:
        # Numérico obligatorio (A, B, E, H)
        for prefix in ("A", "B", "E", "H"):
            self.assertEqual(validate_spanish_tax_id(f"{prefix}-12345674"), f"{prefix}12345674")
            with self.assertRaises(ValidationError):
                validate_spanish_tax_id(f"{prefix}1234567D")

        # Letra obligatoria (N, P, Q, R, S, W)
        for prefix in ("N", "P", "R", "S", "W"):
            self.assertEqual(validate_spanish_tax_id(f"{prefix}1234567D"), f"{prefix}1234567D")
            with self.assertRaises(ValidationError):
                validate_spanish_tax_id(f"{prefix}12345674")
        self.assertEqual(validate_spanish_tax_id("Q2826000H"), "Q2826000H")
        with self.assertRaises(ValidationError):
            validate_spanish_tax_id("Q28260008")

        # Cualquiera de los dos (C, D, F, G, J, U, V)
        for prefix in ("C", "D", "F", "G", "J", "U", "V"):
            self.assertEqual(validate_spanish_tax_id(f"{prefix}12345674"), f"{prefix}12345674")
            self.assertEqual(validate_spanish_tax_id(f"{prefix}1234567D"), f"{prefix}1234567D")
            with self.assertRaises(ValidationError):
                validate_spanish_tax_id(f"{prefix}12345679")

    def test_rejects_synthetic_invalid_cifs_from_legacy_tests(self) -> None:
        self.assertEqual(validate_spanish_tax_id("B11223344"), "B11223344")
        for bad_cif in ("B98765432", "B76543210", "B12345678", "B99988877"):
            with self.assertRaises(ValidationError):
                validate_spanish_tax_id(bad_cif)

    def test_rejects_non_ascii_unicode_digits_in_tax_id_and_phone(self) -> None:
        for unicode_tax_id in ("B١٢٣٤٥٦٧4", "١٢٣٤٥٦٧٨Z", "X١٢٣٤٥٦٧L"):
            with self.assertRaises(ValidationError, msg=f"Debió fallar: {unicode_tax_id!r}"):
                validate_spanish_tax_id(unicode_tax_id)

        for unicode_phone in ("+3٤٦١١٢٢٣٣٤٤", "٦١١٢٢٣٣٤٤"):
            with self.assertRaises(ValueError, msg=f"Debió fallar: {unicode_phone!r}"):
                normalize_e164_phone(unicode_phone)


class SubscriptionModelAndTrialRegistryTests(TestCase):
    """Pruebas de [S2-F1-01]: SubscriptionStatus, trial_ends_at y TrialRegistry."""

    def test_custom_user_subscription_defaults_and_choices(self) -> None:
        user = CustomUser.objects.create_user(
            email="sub_defaults@simbionte.net",
            password="StrongPassword123!",
        )
        self.assertEqual(user.subscription_status, CustomUser.SubscriptionStatus.FREE)
        self.assertIsNone(user.trial_ends_at)
        self.assertEqual(user.sales_rep_code, "")
        self.assertIsNone(user.phone)
        self.assertEqual(
            set(CustomUser.SubscriptionStatus.values),
            {"FREE", "ON_TRIAL", "BETA_FOUNDER", "ACTIVE", "PAST_DUE", "CANCELLED", "EXPIRED"},
        )

    def test_multiple_users_with_blank_or_none_phone_do_not_collide(self) -> None:
        u1 = CustomUser.objects.create_user(email="u1_empty@simbionte.net", password="StrongPassword123!", phone="")
        u2 = CustomUser.objects.create_user(email="u2_spaces@simbionte.net", password="StrongPassword123!", phone="   ")
        u3 = CustomUser.objects.create_user(email="u3_none@simbionte.net", password="StrongPassword123!", phone=None)
        self.assertIsNone(u1.phone)
        self.assertIsNone(u2.phone)
        self.assertIsNone(u3.phone)

        u1.phone = ""
        u1.save(update_fields=["phone"])
        u1.refresh_from_db()
        self.assertIsNone(u1.phone)

    def test_duplicate_non_empty_phone_raises_integrity_error(self) -> None:
        CustomUser.objects.create_user(
            email="dup_phone1@simbionte.net",
            password="StrongPassword123!",
            phone="+34600112233",
        )
        with self.assertRaises(IntegrityError):
            CustomUser.objects.create_user(
                email="dup_phone2@simbionte.net",
                password="StrongPassword123!",
                phone="+34600112233",
            )

    def test_trial_registry_hashes_match_guarantee_registry_and_survive_user_deletion(self) -> None:
        self.assertEqual(
            TrialRegistry.hash_tax_id(" b-12345674 "),
            GuaranteeRefundRegistry.hash_tax_id("B12345674"),
        )
        self.assertEqual(
            TrialRegistry.hash_phone("0034 611-22-33-44"),
            GuaranteeRefundRegistry.hash_phone("+34611223344"),
        )

        owner = CustomUser.objects.create_user(
            email="delete_me@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34611223344",
        )
        Restaurant.objects.create(name="Resto Temporal", owner=owner, tax_id="B12345674")
        entry = TrialRegistry.record_trial(
            tax_id="B-12345674",
            phone="611223344",
            subscription_id="sub_trial_001",
        )
        assert entry is not None

        # Eliminar usuario/restaurante no borra TrialRegistry
        owner.delete()
        self.assertTrue(TrialRegistry.objects.filter(pk=entry.pk).exists())
        self.assertTrue(TrialRegistry.has_used_trial(tax_id="B12345674"))
        self.assertTrue(TrialRegistry.has_used_trial(phone="+34 611 223 344"))
        self.assertFalse(TrialRegistry.has_used_trial(tax_id="B76543214", phone="+34699999999"))
        self.assertFalse(TrialRegistry.has_used_trial())

    def test_trial_registry_blocks_instance_and_queryset_delete(self) -> None:
        entry = TrialRegistry.record_trial(tax_id="B12345674", phone="+34611223344")
        assert entry is not None

        with self.assertRaises(TrialRegistryImmutabilityError):
            entry.delete()
        with self.assertRaises(ValidationError):
            TrialRegistry.objects.filter(pk=entry.pk).delete()
        with self.assertRaises(TrialRegistryImmutabilityError), transaction.atomic():
            TrialRegistry._base_manager.filter(pk=entry.pk).delete()
        self.assertEqual(TrialRegistry.objects.count(), 1)

    def test_trial_registry_record_trial_idempotent_and_merges_partial_hashes(self) -> None:
        self.assertIsNone(TrialRegistry.record_trial(tax_id="", phone=""))

        first = TrialRegistry.record_trial(tax_id="B12345674")
        assert first is not None
        self.assertIsNotNone(first.tax_id_sha256)
        self.assertIsNone(first.phone_sha256)

        # Llamada repetida con mismo tax_id + phone enriquece sin duplicar
        second = TrialRegistry.record_trial(
            tax_id="b-12345674",
            phone="+34 611 223 344",
            subscription_id="sub_trial_merge",
        )
        assert second is not None
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(TrialRegistry.objects.count(), 1)
        second.refresh_from_db()
        self.assertEqual(second.phone_sha256, TrialRegistry.hash_phone("+34611223344"))
        self.assertEqual(second.lemon_squeezy_subscription_id, "sub_trial_merge")

        # Dos registros parciales independientes tampoco rompen en llamada combinada
        TrialRegistry.record_trial(phone="+34622334455")
        combined = TrialRegistry.record_trial(
            tax_id="B12345674",
            phone="+34622334455",
            subscription_id="sub_dup",
        )
        self.assertIsNotNone(combined)
        self.assertEqual(TrialRegistry.objects.count(), 2)

    def test_record_trial_integrity_error_in_create_and_save_preserves_parent_atomic(
        self,
    ) -> None:
        seeded = TrialRegistry.objects.create(
            tax_id_sha256=TrialRegistry.hash_tax_id("B12345674")
        )
        # 1) Carrera en create(): UNIQUE violation dentro de transaction.atomic() padre
        with transaction.atomic():
            with patch.object(
                TrialRegistryQuerySet,
                "first",
                side_effect=[None, None, seeded],
            ):
                resolved = TrialRegistry.record_trial(
                    tax_id="B12345674",
                    phone="+34611223344",
                )
            self.assertIsNotNone(resolved)
            assert resolved is not None
            self.assertEqual(resolved.pk, seeded.pk)
            # La transacción padre sigue sana y permite nuevas consultas
            self.assertEqual(TrialRegistry.objects.count(), 1)

        # 2) Carrera en save() de enriquecimiento parcial dentro de transaction.atomic() padre
        TrialRegistry.objects.create(
            phone_sha256=TrialRegistry.hash_phone("+34611223344")
        )
        with transaction.atomic():
            with patch.object(
                TrialRegistryQuerySet,
                "first",
                side_effect=[seeded, None, seeded],
            ):
                resolved_enrich = TrialRegistry.record_trial(
                    tax_id="B12345674",
                    phone="+34611223344",
                )
            self.assertIsNotNone(resolved_enrich)
            assert resolved_enrich is not None
            self.assertEqual(resolved_enrich.pk, seeded.pk)
            self.assertEqual(TrialRegistry.objects.count(), 2)


class OnboardingAndSerializerSprint2Tests(TestCase):
    """Pruebas de [S2-F1-02]: Onboarding obligatorio, E.164 único y bloqueo CIF."""

    client: APIClient

    def setUp(self) -> None:
        cache.clear()
        caches["throttle_fallback"].clear()
        self.client = APIClient()
        self.owner = CustomUser.objects.create_user(
            email="s2_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            first_name="Lucía",
            last_name="Martín",
        )
        self.other_owner = CustomUser.objects.create_user(
            email="s2_other@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34699887766",
        )
        Restaurant.objects.create(
            name="Restaurante Otro",
            owner=self.other_owner,
            tax_id="B76543214",
        )

    def tearDown(self) -> None:
        cache.clear()
        caches["throttle_fallback"].clear()
        super().tearDown()

    def test_onboarding_requires_valid_spanish_tax_id_and_e164_phone(self) -> None:
        self.client.force_authenticate(user=self.owner)

        # Falta tax_id
        res_missing = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "+34612345678"},
            format="json",
        )
        self.assertEqual(res_missing.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cif", res_missing.json()["error"].lower())

        # tax_id inválido
        res_bad_cif = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "+34612345678", "tax_id": "B98765432"},
            format="json",
        )
        self.assertEqual(res_bad_cif.status_code, status.HTTP_400_BAD_REQUEST)

        # Teléfono inválido
        res_bad_phone = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "abc-123", "tax_id": "B12345674"},
            format="json",
        )
        self.assertEqual(res_bad_phone.status_code, status.HTTP_400_BAD_REQUEST)

        # Teléfono duplicado (en formato no normalizado) -> 400 diferenciado
        res_dup_phone = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "699 88 77 66", "tax_id": "B12345674"},
            format="json",
        )
        self.assertEqual(res_dup_phone.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("teléfono", res_dup_phone.json()["error"].lower())

        # CIF duplicado -> 400 diferenciado
        res_dup_cif = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "+34612345678", "tax_id": "b-76543214"},
            format="json",
        )
        self.assertEqual(res_dup_cif.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cif", res_dup_cif.json()["error"].lower())

        # Reiniciar ventana de throttle para probar alta válida en el mismo caso
        cache.clear()

        # Registro correcto con normalización de CIF y teléfono E.164
        res_ok = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "0034 612 34 56 78", "tax_id": "b-12345674"},
            format="json",
        )
        self.assertEqual(res_ok.status_code, status.HTTP_200_OK)
        body = res_ok.json()
        self.assertEqual(body["user"]["phone"], "+34612345678")
        self.assertEqual(body["user"]["subscription_status"], "FREE")
        self.assertIsNone(body["user"]["trial_ends_at"])
        self.assertEqual(body["restaurant"]["tax_id"], "B12345674")

    def test_onboarding_blocks_tax_id_mutation_when_locked_and_allows_when_free(self) -> None:
        self.client.force_authenticate(user=self.owner)
        res_init = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "612345678", "tax_id": "B12345674"},
            format="json",
        )
        self.assertEqual(res_init.status_code, status.HTTP_200_OK)

        # Mientras esté en FREE sin facturas ni trial, permite corregir CIF
        res_change_free = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "612345678", "tax_id": "B98765431"},
            format="json",
        )
        self.assertEqual(res_change_free.status_code, status.HTTP_200_OK)
        self.assertEqual(res_change_free.json()["restaurant"]["tax_id"], "B98765431")

        # Bloquear al iniciar trial / tener registro en TrialRegistry
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
        self.owner.trial_ends_at = timezone.now() + timedelta(days=7)
        self.owner.save(update_fields=["subscription_status", "trial_ends_at"])

        res_blocked = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe", "phone": "612345678", "tax_id": "B12345674"},
            format="json",
        )
        self.assertEqual(res_blocked.status_code, status.HTTP_400_BAD_REQUEST)

        # Enviar el mismo CIF para actualizar nombre sigue permitido
        res_same_cif = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Casa Pepe Renovado", "phone": "612345678", "tax_id": "B98765431"},
            format="json",
        )
        self.assertEqual(res_same_cif.status_code, status.HTTP_200_OK)

    def test_restaurant_serializer_validates_tax_id_and_blocks_edit_when_locked(self) -> None:
        restaurant = Restaurant.objects.create(
            name="Resto Lock Test",
            owner=self.owner,
            tax_id="B12345674",
        )
        self.client.force_authenticate(user=self.owner)
        url = f"/api/v1/auth/restaurant/{restaurant.id}/"

        # 1. Rechaza CIF inválido
        res_invalid = self.client.patch(url, data={"tax_id": "B98765432"}, format="json")
        self.assertEqual(res_invalid.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. Permite cambiar CIF si está FREE y sin facturas ni TrialRegistry
        res_free_edit = self.client.patch(url, data={"tax_id": "12345678z"}, format="json")
        self.assertEqual(res_free_edit.status_code, status.HTTP_200_OK)
        self.assertEqual(res_free_edit.json()["tax_id"], "12345678Z")

        # 3. Bloquea si hay factura PROCESSED
        Invoice.objects.create(
            restaurant=restaurant,
            supplier="Proveedor Test",
            invoice_number="F-001",
            date=timezone.now().date(),
            subtotal_amount=Decimal("100.00"),
            tax_amount=Decimal("10.00"),
            total_amount=Decimal("110.00"),
            status=Invoice.Status.PROCESSED,
        )
        res_locked_inv = self.client.patch(url, data={"tax_id": "B12345674"}, format="json")
        self.assertEqual(res_locked_inv.status_code, status.HTTP_400_BAD_REQUEST)

        # Editar otro campo o mantener el mismo CIF sigue funcionando
        res_name_only = self.client.patch(url, data={"name": "Resto Lock Nombre"}, format="json")
        self.assertEqual(res_name_only.status_code, status.HTTP_200_OK)

        # 4. Bloquea si existe en TrialRegistry (sobre un restaurante limpio sin facturas)
        trial_owner = CustomUser.objects.create_user(
            email="trial_lock_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34611009988",
        )
        trial_restaurant = Restaurant.objects.create(
            name="Resto Trial Lock Test",
            owner=trial_owner,
            tax_id="B98765431",
        )
        TrialRegistry.record_trial(tax_id="B98765431")
        self.client.force_authenticate(user=trial_owner)
        res_locked_trial = self.client.patch(
            f"/api/v1/auth/restaurant/{trial_restaurant.id}/",
            data={"tax_id": "B12345674"},
            format="json",
        )
        self.assertEqual(res_locked_trial.status_code, status.HTTP_400_BAD_REQUEST)

    def test_me_and_profile_expose_readonly_subscription_fields_and_string_phone(self) -> None:
        trial_end = timezone.now() + timedelta(days=7)
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
        self.owner.trial_ends_at = trial_end
        self.owner.save(update_fields=["subscription_status", "trial_ends_at"])

        self.client.force_authenticate(user=self.owner)
        me_res = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        me_data = me_res.json()
        self.assertEqual(me_data["subscription_status"], "ON_TRIAL")
        self.assertIsNotNone(me_data["trial_ends_at"])
        self.assertEqual(me_data["phone"], "")

        # Mass assignment sobre subscription_status y trial_ends_at bloqueado en /profile/
        patch_res = self.client.patch(
            "/api/v1/auth/profile/",
            data={
                "first_name": "Lucía Editada",
                "subscription_status": "ACTIVE",
                "trial_ends_at": None,
                "phone": "612345678",
            },
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertIsNotNone(self.owner.trial_ends_at)
        self.assertEqual(self.owner.phone, "+34612345678")

    def test_admin_registration_and_readonly_permissions(self) -> None:
        self.assertIn(TrialRegistry, admin.site._registry)
        trial_admin = admin.site._registry[TrialRegistry]
        self.assertIsInstance(trial_admin, TrialRegistryAdmin)

        req = RequestFactory().get("/admin/")
        req.user = CustomUser.objects.create_superuser(
            email="s2_super@simbionte.net",
            password="AdminPassword123!",
        )
        self.assertFalse(trial_admin.has_add_permission(req))
        self.assertFalse(trial_admin.has_change_permission(req))
        self.assertFalse(trial_admin.has_delete_permission(req))

        user_admin = admin.site._registry[CustomUser]
        self.assertIsInstance(user_admin, CustomUserAdmin)
        self.assertIn("subscription_status", user_admin.list_display)
        self.assertIn("subscription_status", user_admin.list_filter)

    def test_admin_restaurant_serializer_whatsapp_optional_e164_and_unique(self) -> None:
        admin_user = CustomUser.objects.create_superuser(
            email="s2_admin_ser@simbionte.net",
            password="AdminPassword123!",
        )

        def _make_request(payload: dict) -> Request:
            wsgi_req = APIRequestFactory().post(
                "/api/v1/auth/admin/users/",
                data=payload,
                format="json",
            )
            wsgi_req.user = admin_user
            return Request(wsgi_req, parsers=[JSONParser()])

        # Sin whatsapp -> crea dos restaurantes con phone=None sin colisionar en UNIQUE
        for idx in (1, 2):
            ser = AdminRestaurantSerializer(
                data={"restaurant_name": f"Resto Sin Tel {idx}"},
                context={"request": _make_request({"contact_name": "Ana"})},
            )
            self.assertTrue(ser.is_valid(), msg=ser.errors)
            resto = ser.save()
            self.assertIsNone(resto.owner.phone)

        # Whatsapp inválido -> ValidationError (HTTP 400)
        ser_bad = AdminRestaurantSerializer(
            data={"restaurant_name": "Resto Bad Tel"},
            context={"request": _make_request({"whatsapp": "no-es-telefono"})},
        )
        self.assertTrue(ser_bad.is_valid(), msg=ser_bad.errors)
        with self.assertRaises(DRFValidationError) as ctx_bad:
            ser_bad.save()
        self.assertIn("whatsapp", ctx_bad.exception.detail)

        # Whatsapp duplicado (formato no normalizado) -> ValidationError (HTTP 400)
        ser_dup = AdminRestaurantSerializer(
            data={"restaurant_name": "Resto Dup Tel"},
            context={"request": _make_request({"whatsapp": "699 88 77 66"})},
        )
        self.assertTrue(ser_dup.is_valid(), msg=ser_dup.errors)
        with self.assertRaises(DRFValidationError) as ctx_dup:
            ser_dup.save()
        self.assertIn("whatsapp", ctx_dup.exception.detail)

        # Whatsapp válido con espacios -> normaliza a E.164
        ser_ok = AdminRestaurantSerializer(
            data={"restaurant_name": "Resto OK Tel"},
            context={"request": _make_request({"whatsapp": "0034 611 99 88 77"})},
        )
        self.assertTrue(ser_ok.is_valid(), msg=ser_ok.errors)
        resto_ok = ser_ok.save()
        self.assertEqual(resto_ok.owner.phone, "+34611998877")

    def test_register_and_user_serializers_translate_integrity_error_on_phone(self) -> None:
        reg_ser = RegisterSerializer(
            data={
                "email": "race_reg@simbionte.net",
                "password": "SimbionteClave!2026",
                "first_name": "Race",
                "last_name": "Test",
                "restaurant_name": "Resto Race",
                "phone": "655443322",
            }
        )
        self.assertTrue(reg_ser.is_valid(), msg=reg_ser.errors)
        with (
            patch.object(
                CustomUser.objects,
                "create_user",
                side_effect=IntegrityError("UNIQUE constraint failed: users_customuser.phone"),
            ),
            self.assertRaises(DRFValidationError) as reg_exc,
        ):
            reg_ser.save()
        detail = reg_exc.exception.detail
        self.assertIsInstance(detail, dict)
        if not isinstance(detail, dict):
            self.fail("Se esperaba un diccionario de errores de validación.")
        self.assertIn("non_field_errors", detail)
        errors = detail["non_field_errors"]
        self.assertIsInstance(errors, list)
        if not isinstance(errors, list):
            self.fail("Se esperaba una lista en non_field_errors.")
        self.assertEqual(
            str(errors[0]),
            "No se pudo completar el registro con los datos proporcionados.",
        )

        user_ser = UserSerializer(
            instance=self.owner,
            data={"phone": "655443322"},
            partial=True,
        )
        self.assertTrue(user_ser.is_valid(), msg=user_ser.errors)
        with (
            patch.object(
                CustomUser,
                "save",
                side_effect=IntegrityError("UNIQUE constraint failed: users_customuser.phone"),
            ),
            self.assertRaises(DRFValidationError) as user_exc,
        ):
            user_ser.save()
        self.assertIn("phone", user_exc.exception.detail)

    def test_restaurant_model_clean_validates_tax_id_and_save_normalizes_blank(self) -> None:
        resto = Restaurant.objects.create(
            name="Resto Blank CIF",
            owner=self.owner,
            tax_id="   ",
        )
        self.assertIsNone(resto.tax_id)

        resto.tax_id = "B98765432"
        with self.assertRaises(ValidationError) as ctx_clean:
            resto.full_clean()
        self.assertIn("tax_id", ctx_clean.exception.message_dict)

        resto.tax_id = " b-12345674 "
        resto.full_clean()
        self.assertEqual(resto.tax_id, "B12345674")

    def test_admin_restaurant_serializer_tax_id_validation_and_lock(self) -> None:
        admin_user = CustomUser.objects.create_superuser(
            email="s2_admin_cif@simbionte.net",
            password="AdminPassword123!",
        )
        wsgi_req = APIRequestFactory().post(
            "/api/v1/auth/admin/users/",
            data={"contact_name": "Admin Chef"},
            format="json",
        )
        wsgi_req.user = admin_user
        req = Request(wsgi_req, parsers=[JSONParser()])

        # 1. Rechaza tax_id inválido en create
        ser_bad_cif = AdminRestaurantSerializer(
            data={"restaurant_name": "Resto Bad CIF", "tax_id": "B98765432"},
            context={"request": req},
        )
        self.assertFalse(ser_bad_cif.is_valid())
        self.assertIn("tax_id", ser_bad_cif.errors)

        # 2. Normaliza y crea con tax_id válido
        ser_ok = AdminRestaurantSerializer(
            data={"restaurant_name": "Resto Admin CIF", "tax_id": "b-12345674"},
            context={"request": req},
        )
        self.assertTrue(ser_ok.is_valid(), msg=ser_ok.errors)
        resto = ser_ok.save()
        self.assertEqual(resto.tax_id, "B12345674")

        # 3. Bloquea mutación de tax_id cuando el propietario está en trial
        resto.owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
        resto.owner.save(update_fields=["subscription_status"])
        ser_locked = AdminRestaurantSerializer(
            instance=resto,
            data={"tax_id": "B98765431"},
            partial=True,
        )
        self.assertFalse(ser_locked.is_valid())
        self.assertIn("tax_id", ser_locked.errors)

    def test_register_anti_enumeration_generic_error_on_email_and_phone_collision(self) -> None:
        # 1. Colisión de email existente -> mensaje genérico sin revelar existencia de email
        res_email = self.client.post(
            "/api/v1/auth/register/",
            data={
                "email": self.other_owner.email.upper(),
                "password": "SimbionteClave!2026",
                "first_name": "Atacante",
                "last_name": "Enum",
                "restaurant_name": "Bar Enum 1",
                "phone": "+34611111111",
            },
            format="json",
        )
        self.assertEqual(res_email.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. Colisión de teléfono existente -> respuesta idéntica sin revelar existencia de teléfono
        res_phone = self.client.post(
            "/api/v1/auth/register/",
            data={
                "email": "nuevo_no_existe@simbionte.net",
                "password": "SimbionteClave!2026",
                "first_name": "Atacante",
                "last_name": "Enum",
                "restaurant_name": "Bar Enum 2",
                "phone": "699 88 77 66",
            },
            format="json",
        )
        self.assertEqual(res_phone.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_email.json(), res_phone.json())
        self.assertEqual(
            res_phone.json()["non_field_errors"],
            ["No se pudo completar el registro con los datos proporcionados."],
        )

        # 3. Carrera concurrente IntegrityError en create() -> mismo payload genérico
        reg_ser = RegisterSerializer(
            data={
                "email": "race_enum@simbionte.net",
                "password": "SimbionteClave!2026",
                "first_name": "Race",
                "last_name": "Enum",
                "restaurant_name": "Resto Race Enum",
                "phone": "+34611222333",
            }
        )
        self.assertTrue(reg_ser.is_valid(), msg=reg_ser.errors)
        with (
            patch.object(
                CustomUser.objects,
                "create_user",
                side_effect=IntegrityError("UNIQUE constraint failed: users_customuser.email"),
            ),
            self.assertRaises(DRFValidationError) as reg_exc,
        ):
            reg_ser.save()
        self.assertIn("non_field_errors", reg_exc.exception.detail)

    def test_auth_register_onboarding_and_profile_rate_limit_5_per_minute(self) -> None:
        cache.clear()
        caches["throttle_fallback"].clear()

        # 1. RegisterView (5/min por IP)
        for idx in range(5):
            r = self.client.post(
                "/api/v1/auth/register/",
                data={"email": f"bad_{idx}"},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        r_reg_6 = self.client.post(
            "/api/v1/auth/register/",
            data={"email": "bad_6"},
            format="json",
        )
        self.assertEqual(r_reg_6.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        # 2. CompleteRegistrationView (5/min por usuario)
        self.client.force_authenticate(user=self.owner)
        for _ in range(5):
            r = self.client.post("/api/v1/auth/onboarding/", data={}, format="json")
            self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        r_onb_6 = self.client.post("/api/v1/auth/onboarding/", data={}, format="json")
        self.assertEqual(r_onb_6.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        # 3. UpdateProfileView comparte AuthMutationRateThrottle (5/min por usuario)
        cache.clear()
        caches["throttle_fallback"].clear()
        for idx in range(5):
            r = self.client.patch(
                "/api/v1/auth/profile/",
                data={"first_name": f"Nombre {idx}"},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_200_OK)
        r_prof_6 = self.client.patch(
            "/api/v1/auth/profile/",
            data={"first_name": "Nombre 6"},
            format="json",
        )
        self.assertEqual(r_prof_6.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

"""
finance/tests_efficiency.py
---------------------------
Suite TDD para el módulo real de Eficiencia Operativa (/api/v1/finance/efficiency/).
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from io import BytesIO
from zoneinfo import ZoneInfo

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APIClient

from finance.models import StaffingConfig, StaffShift, StaffShiftAuditLog
from finance.services.baseline_excel import MAX_COMPRESSED_BYTES
from finance.services.efficiency_service import build_efficiency_overview, import_shifts_from_file
from pos_integrations.models import POSConnection, POSReceipt, POSSaleRecord
from users.models import CustomUser, Restaurant

_MADRID_TZ = ZoneInfo("Europe/Madrid")


class EfficiencyModuleTests(TestCase):
    def setUp(self) -> None:
        self.owner_a = CustomUser.objects.create_user(
            email="owner_a@simbionte.test",
            password="StrongPassword123!",
            first_name="Elena",
            last_name="Owner",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_a = Restaurant.objects.create(
            owner=self.owner_a,
            name="Bistró Alfa",
            tax_id="B11111111",
            is_pro=True,
        )

        self.staff_a = CustomUser.objects.create_user(
            email="staff_a@simbionte.test",
            password="StrongPassword123!",
            first_name="Pablo",
            last_name="Staff",
            role=CustomUser.Role.STAFF,
        )
        self.restaurant_a.staff_members.add(self.staff_a)

        self.owner_b = CustomUser.objects.create_user(
            email="owner_b@simbionte.test",
            password="StrongPassword123!",
            first_name="Marcos",
            last_name="Beta",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_b = Restaurant.objects.create(
            owner=self.owner_b,
            name="Tasca Beta",
            tax_id="B22222222",
            is_pro=True,
        )

        self.api_client = APIClient()

    def _auth(self, user: CustomUser) -> None:
        self.api_client.force_authenticate(user=user)

    def test_empty_initial_state_returns_zero_kpis(self) -> None:
        self._auth(self.owner_a)
        res = self.api_client.get("/api/v1/finance/efficiency/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        self.assertEqual(data["sales_source"], "none")
        self.assertEqual(data["kpis"]["current_staff_count"], 0)
        self.assertEqual(data["kpis"]["active_shifts_count"], 0)
        self.assertEqual(data["kpis"]["avg_sales_per_hour"], 0.0)
        self.assertEqual(data["kpis"]["global_efficiency_pct"], 0)
        self.assertIsNone(data["kpis"]["overstaffed_peak_hour"])
        self.assertIsNone(data["kpis"]["understaffed_peak_hour"])
        self.assertEqual(data["shifts"], [])
        self.assertTrue(len(data["hourly_metrics"]) > 0)
        self.assertTrue(StaffingConfig.objects.filter(restaurant=self.restaurant_a).exists())

    def test_shift_crud_and_validation(self) -> None:
        self._auth(self.owner_a)
        payload = {
            "staff_label": "Carlos Chef",
            "role": "COCINA",
            "hourly_cost": "14.50",
            "start_time": "10:00",
            "end_time": "18:00",
            "is_active": True,
        }
        create_res = self.api_client.post("/api/v1/finance/efficiency/shifts/", payload, format="json")
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        shift_id = create_res.json()["id"]

        list_res = self.api_client.get("/api/v1/finance/efficiency/shifts/")
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.json()), 1)

        patch_res = self.api_client.patch(
            f"/api/v1/finance/efficiency/shifts/{shift_id}/",
            {"hourly_cost": "16.00"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(str(patch_res.json()["hourly_cost"])), Decimal("16.00"))

        bad_res = self.api_client.post(
            "/api/v1/finance/efficiency/shifts/",
            {
                "staff_label": "   ",
                "role": "SALA",
                "hourly_cost": "-5.00",
                "start_time": "10:00",
                "end_time": "18:00",
                "second_start_time": "20:00",
            },
            format="json",
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        del_res = self.api_client.delete(f"/api/v1/finance/efficiency/shifts/{shift_id}/")
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(StaffShift.objects.filter(id=shift_id).exists())

    def test_config_update_midnight_crossing_split_shift_and_apply_ai(self) -> None:
        self._auth(self.owner_a)
        cfg_res = self.api_client.put(
            "/api/v1/finance/efficiency/config/",
            {
                "opening_time": "10:00",
                "closing_time": "02:00",
                "target_sales_per_staff_hour": "150.00",
                "hourly_sales_estimates": {
                    "10:00": 0,
                    "13:00": 300,
                    "14:00": 450,
                    "21:00": 300,
                    "22:00": 300,
                    "00:00": 150,
                },
            },
            format="json",
        )
        self.assertEqual(cfg_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cfg_res.json()["sales_source"], "manual_estimate")
        hours = [m["hour"] for m in cfg_res.json()["hourly_metrics"]]
        self.assertEqual(hours[0], "10:00")
        self.assertEqual(hours[-1], "01:00")
        self.assertIn("00:00", hours)

        # Turno con cruce de medianoche (18:00 - 02:00) y turno partido
        s_night = StaffShift.objects.create(
            restaurant=self.restaurant_a,
            staff_label="Luis Barra",
            role=StaffShift.Role.BARRA,
            hourly_cost=Decimal("12.00"),
            start_time=datetime.time(18, 0),
            end_time=datetime.time(2, 0),
        )
        StaffShift.objects.create(
            restaurant=self.restaurant_a,
            staff_label="Ana Sala",
            role=StaffShift.Role.SALA,
            hourly_cost=Decimal("11.00"),
            start_time=datetime.time(12, 0),
            end_time=datetime.time(16, 0),
            second_start_time=datetime.time(20, 0),
            second_end_time=datetime.time(0, 0),
        )
        s_excess = StaffShift.objects.create(
            restaurant=self.restaurant_a,
            staff_label="Extra Cocina",
            role=StaffShift.Role.COCINA,
            hourly_cost=Decimal("15.00"),
            start_time=datetime.time(10, 0),
            end_time=datetime.time(16, 0),
        )

        ov_res = self.api_client.get("/api/v1/finance/efficiency/")
        self.assertEqual(ov_res.status_code, status.HTTP_200_OK)
        ov = ov_res.json()
        by_hour = {m["hour"]: m for m in ov["hourly_metrics"]}

        # A las 01:00 cubre Luis Barra (cruce de medianoche)
        self.assertEqual(by_hour["01:00"]["staff_scheduled"], 1)
        # A las 13:00 cubren Ana Sala + Extra Cocina = 2
        self.assertEqual(by_hour["13:00"]["staff_scheduled"], 2)
        # A las 21:00 cubren Luis Barra + Ana Sala (tramo 2) = 2
        self.assertEqual(by_hour["21:00"]["staff_scheduled"], 2)
        # A las 10:00 solo Extra Cocina con 0 ventas -> overstaffed
        self.assertEqual(by_hour["10:00"]["status"], "overstaffed")

        # Extra Cocina debe recibir propuesta de recorte y ahorro > 0
        excess_item = next(s for s in ov["shifts"] if s["id"] == s_excess.pk)
        self.assertEqual(excess_item["status"], "optimized")
        self.assertGreater(excess_item["saving_eur"], 0)
        self.assertEqual(excess_item["optimized_start"], "13:00")

        # Aplicar optimización IA al turno
        apply_res = self.api_client.post(
            f"/api/v1/finance/efficiency/shifts/{s_excess.pk}/apply-ai/",
            {},
            format="json",
        )
        self.assertEqual(apply_res.status_code, status.HTTP_200_OK)
        s_excess.refresh_from_db()
        self.assertEqual(s_excess.start_time, datetime.time(13, 0))
        self.assertIsNotNone(s_night.pk)

        audit = StaffShiftAuditLog.objects.get(restaurant=self.restaurant_a, shift=s_excess)
        self.assertEqual(getattr(audit, "changed_by_id", None), self.owner_a.pk)
        self.assertEqual(audit.previous_start_time, datetime.time(10, 0))
        self.assertEqual(audit.previous_end_time, datetime.time(16, 0))
        self.assertEqual(audit.new_start_time, datetime.time(13, 0))
        self.assertEqual(audit.new_end_time, datetime.time.fromisoformat(excess_item["optimized_end"]))
        self.assertEqual(audit.new_end_time, s_excess.end_time)
        self.assertEqual(audit.source, StaffShiftAuditLog.Source.AI_OPTIMIZATION)

        # Ajuste explícito también registra audit log y preserva inmutabilidad append-only
        explicit_res = self.api_client.post(
            f"/api/v1/finance/efficiency/shifts/{s_excess.pk}/apply-ai/",
            {"start_time": "13:30", "end_time": "16:30"},
            format="json",
        )
        self.assertEqual(explicit_res.status_code, status.HTTP_200_OK)
        self.assertEqual(StaffShiftAuditLog.objects.filter(shift=s_excess).count(), 2)
        latest_audit = StaffShiftAuditLog.objects.filter(shift=s_excess).first()
        assert latest_audit is not None
        self.assertEqual(latest_audit.previous_start_time, datetime.time(13, 0))
        self.assertEqual(latest_audit.previous_end_time, s_excess.end_time)
        self.assertEqual(latest_audit.new_start_time, datetime.time(13, 30))
        self.assertEqual(latest_audit.new_end_time, datetime.time(16, 30))
        self.assertEqual(latest_audit.source, StaffShiftAuditLog.Source.MANUAL_EXPLICIT)

        # Inmutabilidad append-only del audit log
        latest_audit.source = StaffShiftAuditLog.Source.AI_OPTIMIZATION
        with self.assertRaises(PermissionError):
            latest_audit.save()
        with self.assertRaises(PermissionError):
            latest_audit.delete()
        with self.assertRaises(PermissionError):
            StaffShiftAuditLog.objects.filter(pk=latest_audit.pk).update(source="HACK")
        with self.assertRaises(PermissionError):
            StaffShiftAuditLog.objects.bulk_update([latest_audit], ["source"])
        with self.assertRaises(PermissionError):
            StaffShiftAuditLog.objects.filter(pk=latest_audit.pk).delete()

        # Al borrar el turno, el log de auditoría sobrevive con shift=None
        s_excess.delete()
        latest_audit.refresh_from_db()
        self.assertIsNone(latest_audit.shift)

    def test_pos_live_sales_aggregation_europe_madrid(self) -> None:
        self._auth(self.owner_a)
        conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.SQUARE,
        )
        now_local = timezone.localtime(timezone.now(), _MADRID_TZ)
        day1_14 = now_local.replace(hour=14, minute=15, second=0, microsecond=0) - datetime.timedelta(days=1)
        day2_14 = now_local.replace(hour=14, minute=45, second=0, microsecond=0) - datetime.timedelta(days=2)

        POSSaleRecord.objects.create(
            connection=conn,
            ticket_number="TKT-1",
            fecha=day1_14,
            total=Decimal("330.00"),
            total_tax=Decimal("30.00"),  # neto = 300
        )
        POSSaleRecord.objects.create(
            connection=conn,
            ticket_number="TKT-2",
            fecha=day2_14,
            total=Decimal("660.00"),
            total_tax=Decimal("60.00"),  # neto = 600
        )

        res = self.api_client.get("/api/v1/finance/efficiency/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        self.assertEqual(data["sales_source"], "pos_live")
        by_hour = {m["hour"]: m for m in data["hourly_metrics"]}
        # Promedio diario a las 14:00 = (300 + 600) / 2 = 450.00
        self.assertEqual(by_hour["14:00"]["sales"], 450.0)
        self.assertEqual(by_hour["14:00"]["staff_optimized"], 3)

    def test_csv_import_valid_with_2400_and_security_rejections(self) -> None:
        self._auth(self.owner_a)
        csv_content = (
            b"Nombre_Empleado,Rol,Coste_Hora_Eur,Inicio_Turno_1,Fin_Turno_1,Inicio_Turno_2,Fin_Turno_2\n"
            b"Carlos Sanchez,Cocina,12.50,12:00,16:00,20:00,24:00\n"
            b"Luis Gomez,Barra,11.00,18:00,02:00,,\n"
        )
        upload = SimpleUploadedFile("horarios.csv", csv_content, content_type="text/csv")
        res = self.api_client.post(
            "/api/v1/finance/efficiency/import/",
            {"file": upload, "replace_existing": "true"},
            format="multipart",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json()["imported_count"], 2)
        carlos = StaffShift.objects.get(restaurant=self.restaurant_a, staff_label="Carlos Sanchez")
        self.assertEqual(carlos.role, StaffShift.Role.COCINA)
        self.assertEqual(carlos.second_end_time, datetime.time(0, 0))

        # CWE-1236 formula injection rejection in CSV
        evil_csv = (
            b"Nombre_Empleado,Rol,Coste_Hora_Eur,Inicio_Turno_1,Fin_Turno_1\n"
            b"=SUM(1,2),Sala,10.00,10:00,16:00\n"
        )
        evil_upload = SimpleUploadedFile("evil.csv", evil_csv, content_type="text/csv")
        evil_res = self.api_client.post(
            "/api/v1/finance/efficiency/import/",
            {"file": evil_upload},
            format="multipart",
        )
        self.assertEqual(evil_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Invalid extension (.exe)
        exe_upload = SimpleUploadedFile("malware.exe", b"MZ\x90\x00", content_type="application/octet-stream")
        exe_res = self.api_client.post(
            "/api/v1/finance/efficiency/import/",
            {"file": exe_upload},
            format="multipart",
        )
        self.assertEqual(exe_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid .xlsx import
        wb = openpyxl.Workbook()
        ws = wb.active
        assert ws is not None
        ws.append(["Nombre_Empleado", "Rol", "Coste_Hora_Eur", "Inicio_Turno_1", "Fin_Turno_1"])
        ws.append(["Sofia Ruiz", "Encargada", 14.0, "09:00", "17:00"])
        buf = BytesIO()
        wb.save(buf)
        xlsx_upload = SimpleUploadedFile(
            "horarios.xlsx",
            buf.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        xlsx_res = self.api_client.post(
            "/api/v1/finance/efficiency/import/",
            {"file": xlsx_upload, "replace_existing": "true"},
            format="multipart",
        )
        self.assertEqual(xlsx_res.status_code, status.HTTP_200_OK)
        self.assertEqual(xlsx_res.json()["imported_count"], 1)

    def test_rbac_staff_forbidden_on_mutations_and_multitenant_isolation(self) -> None:
        shift_a = StaffShift.objects.create(
            restaurant=self.restaurant_a,
            staff_label="Turno Alfa",
            role=StaffShift.Role.SALA,
            hourly_cost=Decimal("12.00"),
            start_time=datetime.time(10, 0),
            end_time=datetime.time(18, 0),
        )

        # STAFF can read overview of their restaurant, with hourly_cost & saving_eur redacted
        self._auth(self.staff_a)
        get_res = self.api_client.get("/api/v1/finance/efficiency/")
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(get_res.json()["shifts"]), 1)
        self.assertIsNone(get_res.json()["shifts"][0]["hourly_cost"])
        self.assertIsNone(get_res.json()["shifts"][0]["saving_eur"])

        # STAFF reading /efficiency/shifts/ also gets hourly_cost redacted to None
        shifts_list_res = self.api_client.get("/api/v1/finance/efficiency/shifts/")
        self.assertEqual(shifts_list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(shifts_list_res.json()), 1)
        self.assertIsNone(shifts_list_res.json()[0]["hourly_cost"])
        shift_detail_res = self.api_client.get(f"/api/v1/finance/efficiency/shifts/{shift_a.pk}/")
        self.assertEqual(shift_detail_res.status_code, status.HTTP_200_OK)
        self.assertIsNone(shift_detail_res.json()["hourly_cost"])

        # Defense-in-Depth: StaffShiftSerializer sin request en context -> fail-closed (hourly_cost=None)
        from finance.serializers import StaffShiftSerializer

        self.assertIsNone(StaffShiftSerializer(shift_a).data["hourly_cost"])

        # Defense-in-Depth: EfficiencyOverviewView con role en minúsculas/anómalo -> fail-closed STAFF
        staff_lower = CustomUser.objects.create_user(
            email="staff_lower@simbionte.test",
            password="StrongPassword123!",
            role="staff",
        )
        self.restaurant_a.staff_members.add(staff_lower)
        self._auth(staff_lower)
        lower_res = self.api_client.get("/api/v1/finance/efficiency/")
        self.assertEqual(lower_res.status_code, status.HTTP_200_OK)
        self.assertIsNone(lower_res.json()["shifts"][0]["hourly_cost"])
        self.assertIsNone(lower_res.json()["shifts"][0]["saving_eur"])

        # STAFF blocked with 403 on all mutations
        self.assertEqual(
            self.api_client.put(
                "/api/v1/finance/efficiency/config/",
                {"opening_time": "08:00", "closing_time": "22:00", "target_sales_per_staff_hour": "160.00"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.api_client.post(
                "/api/v1/finance/efficiency/shifts/",
                {"staff_label": "Hacker", "role": "SALA", "hourly_cost": "10", "start_time": "10:00", "end_time": "14:00"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        csv_upload = SimpleUploadedFile(
            "h.csv",
            b"Nombre_Empleado,Rol,Coste_Hora_Eur,Inicio_Turno_1,Fin_Turno_1\nTest,Sala,10,10:00,15:00\n",
            content_type="text/csv",
        )
        self.assertEqual(
            self.api_client.post(
                "/api/v1/finance/efficiency/import/",
                {"file": csv_upload},
                format="multipart",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.api_client.post(f"/api/v1/finance/efficiency/shifts/{shift_a.pk}/apply-ai/", {}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Multi-tenant isolation: Owner B cannot see or mutate Restaurant A's shifts
        self._auth(self.owner_b)
        b_overview = self.api_client.get("/api/v1/finance/efficiency/")
        self.assertEqual(b_overview.status_code, status.HTTP_200_OK)
        self.assertEqual(b_overview.json()["shifts"], [])

        self.assertEqual(
            self.api_client.get(f"/api/v1/finance/efficiency/shifts/{shift_a.pk}/").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            self.api_client.delete(f"/api/v1/finance/efficiency/shifts/{shift_a.pk}/").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            self.api_client.post(f"/api/v1/finance/efficiency/shifts/{shift_a.pk}/apply-ai/", {}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_import_rejects_oversized_file_without_unbounded_read(self) -> None:
        class DeclaredOversizedFile:
            name = "huge.csv"
            size = MAX_COMPRESSED_BYTES + 1

            def read(self, size: int | None = None) -> bytes:
                raise AssertionError(f"read({size}) no debe invocarse si size declarado excede el límite.")

        with self.assertRaises(DRFValidationError) as declared_ctx:
            import_shifts_from_file(self.restaurant_a, DeclaredOversizedFile())
        self.assertIn("file_too_large", str(declared_ctx.exception.detail))

        class BoundedStreamFile:
            name = "stream.csv"

            def __init__(self) -> None:
                self.read_args: list[int | None] = []

            def read(self, size: int | None = None) -> bytes:
                self.read_args.append(size)
                if size is None:
                    raise AssertionError("read() sin límite no permitido (riesgo DoS).")
                return b"a" * size

        stream = BoundedStreamFile()
        with self.assertRaises(DRFValidationError) as stream_ctx:
            import_shifts_from_file(self.restaurant_a, stream)
        self.assertEqual(stream.read_args, [MAX_COMPRESSED_BYTES + 1])
        self.assertIn("file_too_large", str(stream_ctx.exception.detail))

    def test_efficiency_overview_includes_poster_pos_receipts_madrid_tz_no_double_count(self) -> None:
        utc_tz = ZoneInfo("UTC")
        closed_utc = datetime.datetime(
            timezone.now().year,
            timezone.now().month,
            timezone.now().day,
            13,
            30,
            tzinfo=utc_tz,
        )
        if closed_utc > timezone.now():
            closed_utc -= datetime.timedelta(days=1)
        expected_hour_key = f"{closed_utc.astimezone(_MADRID_TZ).hour:02d}:00"

        StaffingConfig.objects.create(
            restaurant=self.restaurant_a,
            opening_time=datetime.time(0, 0),
            closing_time=datetime.time(23, 59),
            target_sales_per_staff_hour=Decimal("100.00"),
        )
        poster_conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.POSTER,
            merchant_id="PST-EFF",
        )
        # POSSaleRecord: 110 bruto - 10 IVA = 100 neto
        POSSaleRecord.objects.create(
            connection=poster_conn,
            ticket_number="PST-EFF-DUP",
            fecha=closed_utc,
            total=Decimal("110.00"),
            total_tax=Decimal("10.00"),
        )
        # POSReceipt duplicado -> no debe doble contar
        POSReceipt.objects.create(
            tenant=self.restaurant_a,
            poster_transaction_id="PST-EFF-DUP",
            total_amount=Decimal("110.00"),
            payment_method="Card",
            closed_at=closed_utc,
            raw_payload={},
            is_reconciled=False,
        )
        # POSReceipt nuevo sin reconciliar: 55 bruto (IVA 10% est -> 50 neto)
        POSReceipt.objects.create(
            tenant=self.restaurant_a,
            poster_transaction_id="PST-EFF-NEW",
            total_amount=Decimal("55.00"),
            payment_method="Card",
            closed_at=closed_utc,
            raw_payload={},
            is_reconciled=False,
        )

        overview = build_efficiency_overview(self.restaurant_a)
        self.assertEqual(overview["sales_source"], "pos_live")
        hour_row = next(m for m in overview["hourly_metrics"] if m["hour"] == expected_hour_key)
        self.assertEqual(hour_row["sales"], 150.0)

    def test_h28_apply_shift_optimization_scopes_overview_by_shift_day_of_week(self) -> None:
        self._auth(self.owner_a)
        StaffingConfig.objects.create(
            restaurant=self.restaurant_a,
            opening_time=datetime.time(10, 0),
            closing_time=datetime.time(18, 0),
            target_sales_per_staff_hour=Decimal("150.00"),
            hourly_sales_estimates={f"{h:02d}:00": 100.0 for h in range(10, 18)},
        )
        monday_shift = StaffShift.objects.create(
            restaurant=self.restaurant_a,
            staff_label="Turno Lunes",
            role=StaffShift.Role.SALA,
            hourly_cost=Decimal("12.00"),
            day_of_week=0,
            start_time=datetime.time(10, 0),
            end_time=datetime.time(18, 0),
        )
        tuesday_shift = StaffShift.objects.create(
            restaurant=self.restaurant_a,
            staff_label="Turno Martes",
            role=StaffShift.Role.SALA,
            hourly_cost=Decimal("12.00"),
            day_of_week=1,
            start_time=datetime.time(10, 0),
            end_time=datetime.time(18, 0),
        )

        res = self.api_client.post(
            f"/api/v1/finance/efficiency/shifts/{monday_shift.pk}/apply-ai/",
            {"start_time": "11:00", "end_time": "17:00"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        returned_ids = {s["id"] for s in res.json()["shifts"]}
        self.assertIn(monday_shift.pk, returned_ids)
        self.assertNotIn(tuesday_shift.pk, returned_ids)

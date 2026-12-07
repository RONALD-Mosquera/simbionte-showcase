"""
billing/tests/factories.py
--------------------------
Utilidades compartidas por los tests de la cuota Fair Use (Ticket 2.2).
"""

from __future__ import annotations

import shutil
import tempfile
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from finance.models import Invoice
from users.models import CustomUser, Restaurant

PASSWORD = "ClaveSegura123"


class MediaIsolatedTestCase(TestCase):
    """TestCase con `MEDIA_ROOT` en un directorio temporal.

    Los tests que suben archivos de verdad (no solo rutas) deben heredar de
    aquí: sin esto, cada ejecución de la suite iría dejando facturas de prueba
    dentro de `backend/media/`, que es parte del repositorio.
    """

    @classmethod
    def setUpClass(cls):
        cls._media_root = tempfile.mkdtemp(prefix="simbionte-test-media-")
        cls._media_override = override_settings(MEDIA_ROOT=cls._media_root)
        cls._media_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._media_override.disable()
        shutil.rmtree(cls._media_root, ignore_errors=True)


def make_owner(email: str = "owner@simbionte.test", **kwargs) -> CustomUser:
    return CustomUser.objects.create_user(
        email=email,
        password=PASSWORD,
        first_name="Titular",
        last_name="De Prueba",
        role=kwargs.pop("role", CustomUser.Role.OWNER),
        **kwargs,
    )


def make_restaurant(
    email: str = "owner@simbionte.test",
    *,
    is_pro: bool = True,
    plan: str = "PRO",
    name: str = "Local de Prueba",
    tax_id: str | None = None,
    **owner_kwargs,
) -> Restaurant:
    """Restaurante con su propietario.

    `is_pro` se fija en AMBOS modelos: la señal que sincroniza usuario →
    restaurante solo se dispara al guardar el usuario, y aquí el restaurante se
    crea después.
    """
    owner = make_owner(email=email, is_pro=is_pro, subscription_plan=plan, **owner_kwargs)
    return Restaurant.objects.create(owner=owner, name=name, tax_id=tax_id, is_pro=is_pro)


def make_ocr_invoice(
    restaurant: Restaurant,
    *,
    status: str = Invoice.Status.PENDING_OCR,
    supplier: str = "Proveedor Test",
    total: str | None = None,
) -> Invoice:
    """Factura que entró por el pipeline de OCR (tiene archivo).

    Se asigna la ruta del archivo directamente en lugar de subir bytes: lo que
    distingue una factura de OCR de una entrada manual es que **tiene archivo**,
    no que el archivo exista en disco. Así los tests no escriben en `media/`.
    """
    invoice = Invoice.objects.create(
        restaurant=restaurant,
        supplier=supplier,
        status=status,
        source=Invoice.Source.MANUAL,
        total_amount=Decimal(total) if total else None,
    )
    invoice.file.name = "invoices/2026/09/factura-de-prueba.pdf"  # type: ignore
    invoice.save(update_fields=["file"])
    return invoice


def make_manual_invoice(
    restaurant: Restaurant, *, supplier: str = "Entrada Manual", total: str = "10.00"
) -> Invoice:
    """Factura tecleada a mano: sin archivo, nunca pasa por OCR."""
    return Invoice.objects.create(
        restaurant=restaurant,
        supplier=supplier,
        status=Invoice.Status.PROCESSED,
        source=Invoice.Source.MANUAL,
        total_amount=Decimal(total),
    )


def uploaded_pdf(name: str = "factura.pdf") -> SimpleUploadedFile:
    """Archivo mínimo válido para el endpoint de subida."""
    return SimpleUploadedFile(name, b"%PDF-1.4 factura de prueba", content_type="application/pdf")

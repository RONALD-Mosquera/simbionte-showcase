"""
Test de concurrencia de la cuota — el fallo real de todo medidor.

POR QUÉ ESTE TEST ES EL QUE IMPORTA
-----------------------------------
Un contador que se comprueba y luego se incrementa tiene una carrera clásica:
N subidas simultáneas leen el mismo "quedan 3", todas concluyen que caben y
todas pasan. El límite se rebasa siempre y nadie lo nota, porque en secuencial
funciona perfectamente.

La garantía aquí es doble:
  1. `SELECT ... FOR UPDATE` sobre el restaurante serializa las reservas del
     mismo tenant (PostgreSQL).
  2. El índice único sobre `invoice_uuid` impide que la misma factura consuma
     dos unidades, en cualquier backend.

Solo se ejecuta en backends con `SELECT ... FOR UPDATE`: en SQLite la sentencia
es un no-op y el test no probaría nada (daría una falsa sensación de seguridad,
que es peor que no tenerlo).
"""

from __future__ import annotations

import threading
from unittest import skipUnless

from django.db import connection, connections
from django.test import TransactionTestCase, override_settings

from billing.exceptions import QuotaExceeded
from billing.services import fair_use
from billing.tests.factories import make_ocr_invoice, make_restaurant


@skipUnless(
    connection.features.has_select_for_update,
    "Requiere SELECT ... FOR UPDATE (PostgreSQL). En SQLite la sentencia es un no-op.",
)
class ConcurrentReservationTests(TransactionTestCase):
    """`TransactionTestCase`: los hilos necesitan ver transacciones ya confirmadas."""

    def test_simultaneous_uploads_cannot_exceed_the_limit(self):
        limit = 3
        attempts = 8
        restaurant = make_restaurant(email="carrera@simbionte.test")
        invoices = [
            make_ocr_invoice(restaurant, supplier=f"Proveedor {index}")
            for index in range(attempts)
        ]
        barrier = threading.Barrier(attempts)
        outcomes: list[str] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(invoice):
            try:
                barrier.wait(timeout=30)  # todas a la vez: es una carrera de verdad
                fair_use.reserve_invoice_processing(invoice)
                with lock:
                    outcomes.append("admitted")
            except QuotaExceeded:
                with lock:
                    outcomes.append("blocked")
            except BaseException as exc:  # noqa: BLE001 - se reporta al hilo principal
                with lock:
                    errors.append(exc)
            finally:
                connections.close_all()

        with override_settings(
            FAIR_USE_ENFORCEMENT="enforce",
            PLAN_LIMITS={"PRO": {"max_locals": 1, "max_invoices_per_month": limit}},
        ):
            threads = [threading.Thread(target=worker, args=(inv,)) for inv in invoices]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=60)

        self.assertEqual(errors, [], f"Los hilos no deben fallar: {errors}")
        self.assertEqual(len(outcomes), attempts, "Algún hilo no terminó (posible bloqueo).")
        self.assertEqual(
            outcomes.count("admitted"),
            limit,
            f"Con límite {limit} y {attempts} subidas simultáneas se admitieron "
            f"{outcomes.count('admitted')}. La comprobación y la reserva no están "
            f"serializadas.",
        )
        self.assertEqual(fair_use.used_invoices(restaurant), limit)

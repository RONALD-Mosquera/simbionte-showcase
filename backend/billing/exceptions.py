"""
billing/exceptions.py
---------------------
Excepciones del motor Fair Use.
"""

from __future__ import annotations

from typing import Any


class QuotaExceeded(Exception):
    """El tenant ha agotado su cuota de procesamiento del periodo.

    Lleva el payload completo del bloqueo para que la capa HTTP no tenga que
    reconstruirlo: si la vista y el motor calcularan la respuesta por separado,
    podrían discrepar (una diría "te quedan 3" y la otra "estás bloqueado").

    Se lanza **dentro** de la transacción que crea la factura, de modo que
    revertirla deja el sistema exactamente como estaba: ni factura, ni archivo
    huérfano en `PENDING_OCR`.
    """

    def __init__(self, payload: dict[str, Any], message: str = "") -> None:
        super().__init__(message or payload.get("detail", "Cuota de procesamiento agotada."))
        self.payload = payload

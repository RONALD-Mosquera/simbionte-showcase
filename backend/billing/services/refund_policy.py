"""
billing/services/refund_policy.py
---------------------------------
¿Cuándo devuelve el sistema la cuota consumida? (Ticket 2.2, decisión Q1)

REGLA DE NEGOCIO CONFIRMADA
---------------------------
La unidad de cuota se consume al **aceptar** la factura (es la única forma de
que el límite sea a prueba de subidas concurrentes). Si después el
procesamiento falla **por causa nuestra**, la unidad se devuelve. Si falla
**por causa del cliente**, no.

POR QUÉ UNA LISTA EXPLÍCITA Y NO UNA INTUICIÓN
----------------------------------------------
El router OCR ya devuelve códigos estructurados, así que la política no
necesita adivinar: se enumera. Y por defecto **no se devuelve** (fail-closed):
un código nuevo, desconocido o mal formado no regala cuota; genera un registro
y la suite avisa de que hay que clasificarlo.

El sesgo es deliberado: regalar una unidad cuesta céntimos, pero regalar cuota
de forma silenciosa convierte el límite en decorativo. Lo que no se admite es
que la decisión sea implícita.
"""

from __future__ import annotations

#: Versión de esta política. Se persiste en cada devolución para poder
#: responder "¿con qué criterio se devolvió esto?" meses después.
REFUND_POLICY_VERSION = "1"

#: Códigos que devuelven la cuota: el fallo es de la plataforma.
REFUNDABLE_CODES = frozenset(
    {
        "missing_file_bytes",  # no pudimos leer el archivo de nuestro storage
        "provider_error",  # el proveedor LLM falló o no respondió
        "json_parse_error",  # el modelo devolvió algo que no es JSON válido
        "invalid_json_schema",  # el modelo devolvió JSON sin la estructura esperada
        "context_retrieval_failed",  # falló nuestra recuperación de contexto (RAG)
        "simulation_not_allowed",  # configuración nuestra (simulación en producción)
        # Emitidos por la TAREA de OCR (`finance/tasks.py`), no por el router:
        "extraction_failed",  # respuesta del proveedor sin datos extraíbles
        "simulated",  # no hubo trabajo real: el motor corrió en modo demostración
        "budget_cap_exceeded",  # circuit breaker de presupuesto IA impidió procesar la factura
    }
)

#: Códigos que NO devuelven la cuota: el trabajo se hizo o el documento no servía.
NON_REFUNDABLE_CODES = frozenset(
    {
        "documento_invalido",  # el documento no es una factura: lo eligió el cliente
        "document_rejected",  # el modelo rechazó el documento por no ser válido
        "unknown",  # fail-closed ante lo que no sabemos clasificar
    }
)

#: Todo código debe estar exactamente en uno de los dos conjuntos.
REFUND_DECISIONS: dict[str, bool] = {
    **{code: True for code in REFUNDABLE_CODES},
    **{code: False for code in NON_REFUNDABLE_CODES},
}


def canonical_error_code(raw_error: str | None) -> str:
    """Normaliza un error del router a su código canónico.

    El router emite códigos con detalle variable (``provider_error: TimeoutError``,
    ``json_parse_error: Expecting value...``). El sufijo es diagnóstico; la
    decisión de negocio se toma sobre el prefijo.

    >>> canonical_error_code("provider_error: TimeoutError")
    'provider_error'
    >>> canonical_error_code(None)
    'unknown'
    """
    if not raw_error:
        return "unknown"
    code = raw_error.split(":", 1)[0].strip().lower()
    return code or "unknown"


def should_refund(raw_error: str | None) -> bool:
    """¿Devuelve cuota este error? Los códigos no clasificados NO devuelven."""
    return REFUND_DECISIONS.get(canonical_error_code(raw_error), False)


def is_classified(raw_error: str | None) -> bool:
    """¿Este código está en la política? False = hay que clasificarlo."""
    return canonical_error_code(raw_error) in REFUND_DECISIONS

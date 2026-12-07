"""
billing/periods.py
------------------
Ventana temporal de la cuota Fair Use.

POR QUÉ ES UN MÓDULO APARTE
---------------------------
El plan original hablaba de "un contador que se resetea cada mes". Un contador
que se resetea necesita un trabajo que lo resetee, y si ese trabajo falla el
cliente queda bloqueado para siempre. Aquí el periodo es una **clave**
(`"2026-09"`), no un estado que haya que mantener: al cambiar el mes, la
consulta cuenta filas de otra clave y la cuota vuelve sola. No hay reset que
pueda fallar.

Toda la aritmética de fechas vive aquí para que sea verificable de forma
aislada, sin base de datos ni zona horaria del sistema de por medio.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.utils import timezone

#: Formato canónico de un periodo. `"2026-09"` ordena lexicográficamente igual
#: que cronológicamente, lo que permite ordenar periodos con un `ORDER BY`.
PERIOD_FORMAT = "%Y-%m"
PERIOD_LENGTH = len("2026-09")


def current_period(today: date | None = None) -> str:
    """Periodo en curso según la zona horaria activa (no UTC).

    Usar la fecha local importa: a las 23:30 del día 31 en Madrid, UTC ya está
    en el mes siguiente y una factura subida por el cliente se facturaría en un
    mes que para él todavía no ha empezado.
    """
    return (today or timezone.localdate()).strftime(PERIOD_FORMAT)


def parse_period(period: str) -> date:
    """Devuelve el primer día del periodo. Lanza ValueError si el formato es inválido."""
    try:
        year_str, month_str = period.split("-")
        return date(int(year_str), int(month_str), 1)
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError(
            f"Periodo inválido: {period!r}. Se espera el formato 'YYYY-MM'."
        ) from exc


def next_period(period: str) -> str:
    """Periodo siguiente. Diciembre → enero del año siguiente."""
    start = parse_period(period)
    # Se salta al día 28 antes de sumar para no depender de la longitud del mes.
    first_of_next = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first_of_next.strftime(PERIOD_FORMAT)


def period_bounds(period: str) -> tuple[datetime, datetime]:
    """Rango semiabierto ``[inicio, fin)`` en datetimes conscientes de zona.

    Es lo que permite filtrar por ``created_at`` sin depender de cómo esté
    almacenada la zona horaria en la base de datos.
    """
    start = parse_period(period)
    end = parse_period(next_period(period))
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(start, time.min), tz),
        timezone.make_aware(datetime.combine(end, time.min), tz),
    )


def period_of(moment: datetime) -> str:
    """Periodo al que pertenece un instante, en la zona horaria activa."""
    return timezone.localtime(moment).strftime(PERIOD_FORMAT)


def resets_at(period: str) -> datetime:
    """Primer instante del periodo siguiente: cuándo vuelve la cuota."""
    start = parse_period(next_period(period))
    return timezone.make_aware(
        datetime.combine(start, time.min), timezone.get_current_timezone()
    )

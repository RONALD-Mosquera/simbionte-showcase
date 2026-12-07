"""
finance/services/banking/norma43_parser.py
------------------------------------------
Parser determinista (Python puro) del Cuaderno 43 AEB ([S1-F3-05]).

Registros soportados (80 caracteres por línea):
    11 cabecera de cuenta · 22 movimiento · 23 conceptos complementarios (≤5)
    33 totales/saldo final · 88 fin de fichero (ignorado) · 24 (ignorado).

Decisiones documentadas:
    * Importes en céntimos → ``Decimal``. Clave ``1`` = Debe (negativo), ``2`` = Haber (positivo).
    * Cuadre exacto por cuenta: ``saldo_inicial + abonos - cargos == saldo_final``; si falla
      (o los totales declarados en el registro 33 no coinciden) se lanza
      ``Norma43ValidationError`` y no se persiste nada.
    * ``source_hash = sha256(f"{cuenta}|{fecha_op}|{importe_firmado}|{concepto}|{seq}")`` donde
      ``seq`` es el ordinal de ocurrencia de movimientos idénticos (fecha, importe, concepto) dentro
      de la cuenta. Así dos cafés iguales el mismo día siguen siendo distintos, pero un extracto
      solapado reproduce los mismos hashes y no duplica.
"""

from __future__ import annotations

import datetime
import hashlib
from dataclasses import dataclass, field
from decimal import Decimal

from finance.models import BankConnection

from .base import (
    BankingError,
    NormalizedTransactionDTO,
    persist_normalized_transactions,
)
from .normalizer_es import SpanishBankTransactionNormalizer

LINE_LENGTH = 80
EUR_CURRENCY_CODE = "978"
MAX_COMPLEMENTARY_RECORDS = 5
DEBIT = "1"
CREDIT = "2"


class Norma43ValidationError(BankingError):
    """El fichero no es un Cuaderno 43 válido o no cuadra."""


@dataclass(frozen=True)
class Norma43ParseResult:
    transactions: tuple[NormalizedTransactionDTO, ...]
    accounts: tuple[str, ...]


@dataclass(frozen=True)
class Norma43ImportResult:
    created: int
    duplicates: int
    accounts: int


@dataclass
class _Movement:
    date: datetime.date
    amount: Decimal
    ref1: str
    ref2: str
    concepts: list[str] = field(default_factory=list)


@dataclass
class _Account:
    ref: str
    opening: Decimal
    movements: list[_Movement] = field(default_factory=list)


def _decode(content: bytes) -> str:
    if b"\x00" in content:
        raise Norma43ValidationError("El fichero contiene datos binarios; no es un Norma 43.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("iso-8859-1")
    return text


def _money(raw: str, sign: str, label: str) -> Decimal:
    if not raw.isdigit():
        raise Norma43ValidationError(f"Importe no numérico en {label}.")
    if sign not in (DEBIT, CREDIT):
        raise Norma43ValidationError(f"Clave Debe/Haber inválida ({sign!r}) en {label}.")
    value = Decimal(int(raw)).scaleb(-2)
    return -value if sign == DEBIT else value


def _unsigned(raw: str, label: str) -> Decimal:
    if not raw.isdigit():
        raise Norma43ValidationError(f"Importe no numérico en {label}.")
    return Decimal(int(raw)).scaleb(-2)


def _date(raw: str, label: str) -> datetime.date:
    if len(raw) != 6 or not raw.isdigit():
        raise Norma43ValidationError(f"Fecha inválida en {label}: {raw!r}.")
    try:
        return datetime.date(2000 + int(raw[0:2]), int(raw[2:4]), int(raw[4:6]))
    except ValueError as exc:
        raise Norma43ValidationError(f"Fecha inexistente en {label}: {raw!r}.") from exc


class Norma43Parser:
    def __init__(self, normalizer: SpanishBankTransactionNormalizer | None = None) -> None:
        self._normalizer = normalizer or SpanishBankTransactionNormalizer()

    def parse(self, content: bytes) -> Norma43ParseResult:
        text = _decode(content)
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            raise Norma43ValidationError("El fichero Norma 43 está vacío.")

        accounts: list[_Account] = []
        current: _Account | None = None
        movement: _Movement | None = None
        dtos: list[NormalizedTransactionDTO] = []

        for number, line in enumerate(lines, start=1):
            if len(line) != LINE_LENGTH:
                raise Norma43ValidationError(
                    f"Línea {number}: longitud {len(line)} (se esperan {LINE_LENGTH} caracteres)."
                )
            code = line[0:2]
            if code == "11":
                if current is not None:
                    raise Norma43ValidationError(f"Línea {number}: cabecera 11 sin cerrar la cuenta anterior (33).")
                if line[47:50] != EUR_CURRENCY_CODE:
                    raise Norma43ValidationError(f"Línea {number}: sólo se admite divisa 978 (EUR).")
                current = _Account(
                    ref=line[2:20],
                    opening=_money(line[33:47], line[32], f"línea {number} (saldo inicial)"),
                )
                movement = None
            elif code == "22":
                current = self._require_account(current, number, "22")
                movement = _Movement(
                    date=_date(line[10:16], f"línea {number}"),
                    amount=_money(line[28:42], line[27], f"línea {number}"),
                    ref1=line[52:64].strip(),
                    ref2=line[64:80].strip(),
                )
                current.movements.append(movement)
            elif code == "23":
                if movement is None:
                    raise Norma43ValidationError(f"Línea {number}: registro 23 sin movimiento 22 previo.")
                if len(movement.concepts) >= MAX_COMPLEMENTARY_RECORDS:
                    raise Norma43ValidationError(
                        f"Línea {number}: más de {MAX_COMPLEMENTARY_RECORDS} registros 23 en un movimiento."
                    )
                movement.concepts.append(" ".join(p for p in (line[4:42].strip(), line[42:80].strip()) if p))
            elif code == "33":
                current = self._require_account(current, number, "33")
                self._check_closing(current, line, number)
                dtos.extend(self._to_dtos(current))
                accounts.append(current)
                current, movement = None, None
            elif code in ("88", "24"):
                continue
            else:
                raise Norma43ValidationError(f"Línea {number}: tipo de registro desconocido {code!r}.")

        if current is not None:
            raise Norma43ValidationError("Cuenta sin registro de totales 33.")
        if not accounts:
            raise Norma43ValidationError("El fichero no contiene ninguna cuenta Norma 43.")
        return Norma43ParseResult(tuple(dtos), tuple(a.ref for a in accounts))

    @staticmethod
    def _require_account(account: _Account | None, number: int, code: str) -> _Account:
        if account is None:
            raise Norma43ValidationError(f"Línea {number}: registro {code} sin cabecera 11.")
        return account

    @staticmethod
    def _check_closing(account: _Account, line: str, number: int) -> None:
        if line[2:20] != account.ref:
            raise Norma43ValidationError(f"Línea {number}: el registro 33 no pertenece a la cuenta de la cabecera 11.")
        if line[73:76] != EUR_CURRENCY_CODE:
            raise Norma43ValidationError(f"Línea {number}: sólo se admite divisa 978 (EUR).")
        declared_debits = _unsigned(line[25:39], f"línea {number} (total debe)")
        declared_credits = _unsigned(line[44:58], f"línea {number} (total haber)")
        final_balance = _money(line[59:73], line[58], f"línea {number} (saldo final)")

        debits = sum((-m.amount for m in account.movements if m.amount < 0), Decimal("0"))
        credits = sum((m.amount for m in account.movements if m.amount > 0), Decimal("0"))
        if debits != declared_debits or credits != declared_credits:
            raise Norma43ValidationError(
                f"Totales del registro 33 no coinciden con los movimientos (cuenta {account.ref}): "
                f"calculado debe={debits} haber={credits}, declarado debe={declared_debits} haber={declared_credits}."
            )
        expected = account.opening + credits - debits
        if expected != final_balance:
            raise Norma43ValidationError(
                f"El extracto no cuadra (cuenta {account.ref}): saldo inicial {account.opening} + abonos {credits} "
                f"- cargos {debits} = {expected}, pero el saldo final es {final_balance}."
            )

    def _to_dtos(self, account: _Account) -> list[NormalizedTransactionDTO]:
        occurrences: dict[tuple[datetime.date, Decimal, str], int] = {}
        result: list[NormalizedTransactionDTO] = []
        for mov in account.movements:
            parts = mov.concepts or [p for p in (mov.ref1, mov.ref2) if p] or ["MOVIMIENTO NORMA43"]
            normalized = self._normalizer.normalize_text(None, parts, mov.amount)
            concept = " ".join(parts)
            key = (mov.date, mov.amount, concept)
            seq = occurrences.get(key, 0)
            occurrences[key] = seq + 1
            digest = hashlib.sha256(
                f"{account.ref}|{mov.date.isoformat()}|{mov.amount}|{concept}|{seq}".encode()
            ).hexdigest()
            result.append(
                NormalizedTransactionDTO(
                    external_id=f"n43-{digest}",
                    booking_date=mov.date,
                    amount=mov.amount,
                    currency="EUR",
                    description=normalized.description,
                    raw_remittance_info=normalized.raw_remittance_info,
                    merchant_name=None,
                    tags=normalized.tags,
                    source_hash=digest,
                )
            )
        return result


def import_norma43_file(connection: BankConnection, content: bytes) -> Norma43ImportResult:
    """Parsea y valida TODO el fichero antes de persistir; la inserción es atómica e idempotente."""
    parsed = Norma43Parser().parse(content)
    created, duplicates = persist_normalized_transactions(
        connection, list(parsed.transactions), update_existing=False
    )
    return Norma43ImportResult(created=created, duplicates=duplicates, accounts=len(parsed.accounts))

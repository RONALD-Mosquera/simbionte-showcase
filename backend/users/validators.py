"""
users/validators.py
-------------------
Validadores matemáticos oficiales (AEAT) para identificación fiscal española
(NIF/DNI, NIE y CIF) en Simbionte.
"""

from __future__ import annotations

import re

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

_TAX_ID_CLEANUP_RE = re.compile(r"[\s\-]+")
_DNI_RE = re.compile(r"^[0-9]{8}[A-Z]$")
_NIE_RE = re.compile(r"^[XYZ][0-9]{7}[A-Z]$")
_CIF_RE = re.compile(r"^[ABCDEFGHJNPQRSUVW][0-9]{7}[0-9A-J]$")

_DNI_CONTROL_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
_NIE_PREFIX_MAP = {"X": "0", "Y": "1", "Z": "2"}
_CIF_CONTROL_LETTERS = "JABCDEFGHI"
_CIF_NUMERIC_ONLY = frozenset("ABEH")
_CIF_LETTER_ONLY = frozenset("NPQRSW")


def normalize_spanish_tax_id(raw_value: str) -> str:
    """
    Normaliza un NIF/CIF/NIE español eliminando espacios y guiones y
    convirtiéndolo a mayúsculas.
    """
    if not isinstance(raw_value, str):
        raise ValidationError(
            _("El CIF/NIF/NIE debe ser una cadena de texto."),
            code="invalid_tax_id",
        )
    return _TAX_ID_CLEANUP_RE.sub("", raw_value.strip().upper())


def _validate_cif_checksum(cleaned: str) -> bool:
    org_type = cleaned[0]
    digits = cleaned[1:8]
    control = cleaned[8]

    even_sum = sum(int(digits[idx]) for idx in (1, 3, 5))
    odd_sum = sum(
        ((int(digits[idx]) * 2) // 10) + ((int(digits[idx]) * 2) % 10)
        for idx in (0, 2, 4, 6)
    )
    control_digit = (10 - ((even_sum + odd_sum) % 10)) % 10
    control_letter = _CIF_CONTROL_LETTERS[control_digit]

    if org_type in _CIF_NUMERIC_ONLY:
        return control == str(control_digit)
    if org_type in _CIF_LETTER_ONLY:
        return control == control_letter
    return control in (str(control_digit), control_letter)


def validate_spanish_tax_id(raw_value: str) -> str:
    """
    Valida matemáticamente un NIF/DNI, NIE o CIF español según el algoritmo oficial AEAT.
    Devuelve el identificador normalizado en mayúsculas sin espacios ni guiones.
    Lanza `django.core.exceptions.ValidationError` si es inválido.
    """
    cleaned = normalize_spanish_tax_id(raw_value)
    if not cleaned:
        raise ValidationError(
            _("El CIF/NIF/NIE del restaurante es obligatorio."),
            code="invalid_tax_id",
        )

    if _DNI_RE.fullmatch(cleaned):
        expected_letter = _DNI_CONTROL_LETTERS[int(cleaned[:8]) % 23]
        if cleaned[8] != expected_letter:
            raise ValidationError(
                _("El dígito de control del NIF/DNI no es válido."),
                code="invalid_tax_id",
            )
        return cleaned

    if _NIE_RE.fullmatch(cleaned):
        numeric_part = _NIE_PREFIX_MAP[cleaned[0]] + cleaned[1:8]
        expected_letter = _DNI_CONTROL_LETTERS[int(numeric_part) % 23]
        if cleaned[8] != expected_letter:
            raise ValidationError(
                _("El dígito de control del NIE no es válido."),
                code="invalid_tax_id",
            )
        return cleaned

    if _CIF_RE.fullmatch(cleaned):
        if not _validate_cif_checksum(cleaned):
            raise ValidationError(
                _("El dígito de control del CIF no es válido."),
                code="invalid_tax_id",
            )
        return cleaned

    raise ValidationError(
        _("Formato de CIF/NIF/NIE español inválido."),
        code="invalid_tax_id",
    )

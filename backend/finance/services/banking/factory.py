"""finance/services/banking/factory.py — Selección de adapter ([S1-F3-01])."""

from __future__ import annotations

from django.conf import settings

from .base import BankProviderAdapter, UnsupportedProviderError

DEFAULT_PROVIDER = "PLAID"


def get_bank_adapter(provider: str | None = None) -> BankProviderAdapter:
    """
    Devuelve el adapter online del proveedor indicado o, si es ``None``,
    el definido en ``settings.BANKING_DEFAULT_PROVIDER`` (``PLAID``).

    ``NORMA43`` no es un adapter online (importación de ficheros) y lanza
    ``UnsupportedProviderError``.
    """
    code = str(provider or getattr(settings, "BANKING_DEFAULT_PROVIDER", "") or DEFAULT_PROVIDER)
    code = code.strip().upper()

    if code == "GOCARDLESS":
        from .gocardless_adapter import GoCardlessAdapter

        return GoCardlessAdapter()
    if code == "PLAID":
        from .plaid_adapter import PlaidAdapter

        return PlaidAdapter()
    if code == "NORMA43":
        raise UnsupportedProviderError(
            "NORMA43 no es un proveedor online: usa Norma43Parser / import-norma43."
        )
    raise UnsupportedProviderError(f"Proveedor bancario no soportado: {code!r}.")

"""
users/signals.py
-----------------
Señales de Django para la app users.

Sincroniza el campo is_pro del Restaurant con el del CustomUser
cuando el webhook de Lemon Squeezy actualiza el plan del usuario.
"""

from __future__ import annotations

import logging

from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _

from .models import CustomUser, TrialRegistry, TrialRegistryImmutabilityError

logger = logging.getLogger(__name__)


@receiver(post_save, sender=CustomUser)
def sync_restaurant_is_pro(
    sender: type[CustomUser],
    instance: CustomUser,
    created: bool,
    **kwargs,
) -> None:
    """
    Sincroniza el campo 'is_pro' entre el CustomUser y su Restaurant.

    Se dispara cada vez que se guarda un CustomUser. Si el campo is_pro
    del usuario ha cambiado (ej: webhook de Lemon Squeezy), actualiza
    el espejo en el Restaurant para mantener consistencia.
    """
    if created:
        # En el registro, la señal se dispara antes de que el Restaurant
        # se cree (lo crea el serializer después). No hay nada que sincronizar.
        return

    try:
        restaurant = instance.restaurant
        if restaurant.is_pro != instance.is_pro:
            restaurant.is_pro = instance.is_pro
            restaurant.save(update_fields=["is_pro"])
            logger.info(
                "Sincronizado is_pro=%s → Restaurant id=%s (user_id=%s)",
                instance.is_pro, restaurant.pk, instance.pk,
            )
    except CustomUser.restaurant.RelatedObjectDoesNotExist:
        # El usuario STAFF o ADMIN_SIMBIONTE no tiene Restaurant propio.
        pass
    except Exception as exc:
        logger.error(
            "Error sincronizando is_pro para user_id=%s: %s",
            instance.pk, exc,
        )


@receiver(pre_delete, sender=TrialRegistry)
def block_trial_registry_physical_delete(
    sender: type[TrialRegistry],
    instance: TrialRegistry,
    **kwargs,
) -> None:
    """Defensa en profundidad: impide borrado incluso vía _base_manager.delete()."""
    raise TrialRegistryImmutabilityError(
        _("TrialRegistry es inmutable y no puede ser eliminado.")
    )

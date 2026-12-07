"""
users/tasks.py
--------------
Tareas asíncronas de Celery para la app users (Simbionte v1.0).

Maneja el envío desacoplado de notificaciones por correo electrónico
para prevenir bloqueos I/O en peticiones HTTP síncronas.
"""

from __future__ import annotations

import logging
from celery import shared_task
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.core.mail import send_mail

logger = logging.getLogger("users")


@shared_task(bind=True, max_retries=3, default_retry_delay=10)
def send_feedback_email_task(self, feedback_id: int) -> dict:
    """
    Despacha el correo de notificación de feedback de forma asíncrona.

    Args:
        feedback_id: ID del registro UserFeedback en base de datos.
    """
    from .models import UserFeedback

    try:
        feedback = UserFeedback.objects.select_related("user").get(id=feedback_id)
    except UserFeedback.DoesNotExist:
        logger.error("[UserFeedback Task] Feedback con id=%s no encontrado. Abortando.", feedback_id)
        return {"status": "error", "error": "feedback_not_found"}

    user = feedback.user
    restaurant_name = user.email if user else "Anónimo"
    if user:
        try:
            restaurant = getattr(user, "get_restaurant", None)
            if restaurant:
                restaurant_name = restaurant.name
        except (ObjectDoesNotExist, AttributeError) as err:
            logger.warning("[UserFeedback Task] No se pudo obtener restaurante para user %s: %s", user.id, err)
            restaurant_name = user.email

    stars = "⭐" * max(1, min(5, feedback.rating))
    user_email_str = user.email if user else "Anónimo"
    date_str = feedback.created_at.strftime("%d/%m/%Y %H:%M")

    email_body = f"""
Nuevo Feedback recibido en Simbionte
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🏪 Restaurante: {restaurant_name}
👤 Usuario:     {user_email_str}
📅 Fecha:       {date_str}

{stars} Valoración: {feedback.rating}/5

💬 Mensaje:
{feedback.message}

📱 WhatsApp: {feedback.whatsapp or 'No proporcionado'}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Motor Simbionte v1.0 — Feedback Automático
    """.strip()

    try:
        send_mail(
            subject=f"[Simbionte Feedback] {stars} {restaurant_name}",
            message=email_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=["info@simbionte.net"],
            fail_silently=False,
        )
        logger.info(
            "[UserFeedback Task] Email de feedback #%d despachado exitosamente (restaurante='%s')",
            feedback.id, restaurant_name,
        )
        return {"status": "success", "feedback_id": feedback_id}

    except Exception as exc:
        logger.error(
            "[UserFeedback Task] Fallo al enviar email para feedback #%d: %s (retry %s/%s)",
            feedback_id, exc, self.request.retries, self.max_retries,
        )
        raise self.retry(exc=exc) from exc

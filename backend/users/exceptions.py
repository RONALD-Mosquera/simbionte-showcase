from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status
import logging

logger = logging.getLogger(__name__)

def custom_exception_handler(exc, context):
    # Call REST framework's default exception handler first,
    # to get the standard error response.
    response = exception_handler(exc, context)

    if response is not None:
        if isinstance(response.data, dict):
            response.data['status_code'] = response.status_code
        elif isinstance(response.data, list):
            response.data = {
                'errors': response.data,
                'status_code': response.status_code
            }
    else:
        # Unexpected error (500)
        logger.exception("In-app unhandled exception: %s", str(exc))

        data = {
            'error': 'Un error inesperado ha ocurrido. Nuestro equipo ha sido notificado.',
            'status_code': 500
        }
        response = Response(data, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    return response

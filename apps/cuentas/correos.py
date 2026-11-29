import logging
import smtplib

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email


logger = logging.getLogger(__name__)


def configuracion_correo_disponible():
    if settings.EMAIL_BACKEND.endswith('locmem.EmailBackend'):
        return True
    return bool(
        settings.EMAIL_HOST
        and settings.EMAIL_HOST_USER
        and settings.EMAIL_HOST_PASSWORD
        and settings.DEFAULT_FROM_EMAIL
    )


def enviar_correo(destinatario, asunto, contenido, *, remitente=None, sender=None):
    if not destinatario:
        logger.error('No se puede enviar %r: falta el destinatario.', asunto)
        return False

    destinatario = str(destinatario).strip()
    try:
        validate_email(destinatario)
    except ValidationError:
        logger.error('No se puede enviar %r: destinatario inválido %s.', asunto, destinatario)
        return False

    if not configuracion_correo_disponible():
        logger.error(
            'No se puede enviar %r: configura EMAIL_HOST_PASSWORD y las credenciales SMTP.',
            asunto,
        )
        return False

    try:
        enviados = (sender or send_mail)(
            asunto,
            contenido,
            remitente or settings.DEFAULT_FROM_EMAIL,
            [destinatario],
            fail_silently=False,
        )
    except (ImproperlyConfigured, OSError, smtplib.SMTPException):
        logger.exception('No se pudo enviar el correo %r a %s.', asunto, destinatario)
        return False

    if enviados != 1:
        logger.error('El backend no aceptó el correo %r para %s.', asunto, destinatario)
        return False
    return True

import logging
import smtplib

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.template.loader import render_to_string


logger = logging.getLogger(__name__)


def configuracion_correo_disponible():
    """Comprueba si el backend de pruebas o las credenciales de correo est?n disponibles."""
    if settings.EMAIL_BACKEND.endswith(('locmem.EmailBackend', 'console.EmailBackend')):
        return True
    return bool(
        settings.EMAIL_HOST
        and settings.EMAIL_HOST_USER
        and settings.EMAIL_HOST_PASSWORD
        and (settings.DEFAULT_FROM_EMAIL or settings.EMAIL_HOST_USER)
    )


def enviar_correo(
    destinatario,
    asunto,
    contenido,
    *,
    remitente=None,
    sender=None,
    html_contenido=None,
):
    """Valida el destinatario y env?a el mensaje; devuelve falso ante errores de configuraci?n o env?o."""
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
        remitente_final = remitente or settings.DEFAULT_FROM_EMAIL or settings.EMAIL_HOST_USER
        opciones = {'html_message': html_contenido} if html_contenido else {}
        enviados = (sender or send_mail)(
            asunto,
            contenido,
            remitente_final,
            [destinatario],
            fail_silently=False,
            **opciones,
        )
    except (ImproperlyConfigured, OSError, smtplib.SMTPException):
        logger.exception('No se pudo enviar el correo %r a %s.', asunto, destinatario)
        return False

    if enviados != 1:
        logger.error('El backend no aceptó el correo %r para %s.', asunto, destinatario)
        return False
    return True


def notificar_inactivacion_cuenta(usuario, motivo='', *, request=None):
    """Env?a el aviso de inactivaci?n y advierte en la sesi?n si falla."""
    nombre = usuario.get_full_name().strip() or usuario.email
    rol = usuario.get_rol_display()
    motivo_limpio = (motivo or '').strip()
    asunto = 'Tu cuenta en MaquiRent ha sido inactivada'
    texto_motivo = f'\nMotivo: {motivo_limpio}\n' if motivo_limpio else '\n'
    contenido = (
        f'Hola {nombre},\n\n'
        f'Te informamos que un administrador ha inactivado tu cuenta de {rol} en MaquiRent. '
        'Mientras permanezca inactiva, no podrás iniciar sesión en la plataforma.'
        f'{texto_motivo}\n'
        'Si necesitas más información o deseas solicitar la reactivación, comunícate con un administrador.\n\n'
        'Equipo MaquiRent'
    )
    html_contenido = render_to_string(
        'cuentas/emails/cuenta_inactivada.html',
        {
            'asunto': asunto,
            'nombre': nombre,
            'correo': usuario.email,
            'rol': rol,
            'motivo': motivo_limpio,
        },
    )
    enviado = enviar_correo(
        usuario.email,
        asunto,
        contenido,
        html_contenido=html_contenido,
    )
    if not enviado and request is not None:
        messages.warning(
            request,
            f'La cuenta fue inactivada, pero no se pudo enviar el correo de aviso a {usuario.email}.',
        )
    return enviado
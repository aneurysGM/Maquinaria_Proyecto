import logging

from django.contrib import messages
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse

from apps.cuentas.correos import enviar_correo

logger = logging.getLogger(__name__)

PLANTILLA_CORREO_ALQUILER = 'alquileres/emails/notificacion_alquiler.html'

ESTILOS_ETIQUETA = {
    'recibida': ('Recibida', '#ffc107', '#111111'),
    'aprobada': ('Aprobada', '#16a34a', '#ffffff'),
    'rechazada': ('Rechazada', '#dc2626', '#ffffff'),
    'indisponibilidad': ('Disponibilidad', '#ffc107', '#111111'),
    'reprogramacion': ('Nueva fecha', '#ffc107', '#111111'),
    'vencida': ('Plazo vencido', '#dc2626', '#ffffff'),
    'cancelada': ('Cancelada', '#dc2626', '#ffffff'),
    'atraso': ('Recordatorio', '#f59e0b', '#111111'),
}


def _nombre_cliente(cliente):
    """Devuelve el nombre completo del cliente o su correo si no tiene nombre."""
    return cliente.get_full_name().strip() or cliente.email


def _url_mis_alquileres(request):
    """Construye la URL absoluta de los alquileres cuando existe una solicitud web."""
    if request is None:
        return None
    try:
        return request.build_absolute_uri(reverse('alquileres:solicitud_lista'))
    except Exception:
        return None


def _renderizar_html(
    *,
    asunto,
    titulo,
    nombre,
    parrafos,
    detalles=None,
    nota_destacada=None,
    cta_url=None,
    cta_texto='Ver en Mis alquileres',
    tipo='recibida',
):
    """Renderiza el correo de alquiler con el estilo y los datos del aviso."""
    etiqueta, badge_bg, badge_color = ESTILOS_ETIQUETA.get(
        tipo, ('Aviso', '#ffc107', '#111111')
    )
    return render_to_string(
        PLANTILLA_CORREO_ALQUILER,
        {
            'asunto': asunto,
            'titulo': titulo,
            'nombre': nombre,
            'parrafos': parrafos,
            'detalles': detalles or [],
            'nota_destacada': nota_destacada,
            'cta_url': cta_url,
            'cta_texto': cta_texto,
            'etiqueta': etiqueta,
            'badge_bg': badge_bg,
            'badge_color': badge_color,
        },
    )


def _enviar_correo(request, destinatario, asunto, contenido, *, html_contenido=None):
    """Envía el correo de notificación y registra los errores de envío."""
    if not destinatario:
        logger.error('No se pudo enviar el aviso de alquiler: el cliente no tiene correo.')
        if request is not None:
            messages.error(
                request,
                'El aviso quedó guardado en Mis alquileres, pero el cliente no tiene un correo registrado.',
            )
        return False

    if not enviar_correo(
        destinatario,
        asunto,
        contenido,
        sender=send_mail,
        html_contenido=html_contenido,
    ):
        logger.error('No se pudo enviar un aviso de alquiler a %s.', destinatario)
        if request is not None:
            messages.error(
                request,
                f'El aviso quedó guardado en Mis alquileres, pero no se pudo enviar el correo a {destinatario}.',
            )
        return False
    return True


def notificar_indisponibilidad(solicitud, motivo, *, request=None):
    """Notifica al cliente que la unidad solicitada no está disponible."""
    cliente = solicitud.cliente
    maquinaria = solicitud.unidad.maquinaria
    nombre = _nombre_cliente(cliente)
    asunto = f'Actualización de tu solicitud de alquiler #{solicitud.pk}'
    contenido = (
        f'Hola {nombre},\n\n'
        f'No podremos atender tu solicitud de {maquinaria.nombre} '
        f'entre el {solicitud.fecha_inicio:%d/%m/%Y} y el {solicitud.fecha_fin:%d/%m/%Y}.\n\n'
        f'Motivo: {motivo}\n\n'
        'En Mis alquileres puedes aceptar el aplazamiento hasta que la maquinaria '
        'esté disponible o cancelar la solicitud. Si la aplazas, te avisaremos '
        'cuando se programe la nueva fecha y deberás completar el pago antes del inicio.\n\n'
        'Saludos cordiales,\nEquipo de alquileres'
    )
    html_contenido = _renderizar_html(
        asunto=asunto,
        titulo=f'Actualización de tu solicitud #{solicitud.pk}',
        nombre=nombre,
        parrafos=[
            f'No podremos atender tu solicitud de {maquinaria.nombre} en las fechas indicadas.',
            'En Mis alquileres puedes aceptar el aplazamiento hasta que la maquinaria esté disponible o cancelar la solicitud.',
        ],
        detalles=[
            ('Solicitud', f'#{solicitud.pk}'),
            ('Maquinaria', maquinaria.nombre),
            ('Fechas solicitadas', f'{solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y}'),
            ('Motivo', motivo),
        ],
        nota_destacada='Si decides aplazarla, te avisaremos cuando se programe la nueva fecha y deberás completar el pago antes del inicio.',
        cta_url=_url_mis_alquileres(request),
        tipo='indisponibilidad',
    )
    return _enviar_correo(request, cliente.email, asunto, contenido, html_contenido=html_contenido)


def notificar_solicitud_recibida(solicitud, *, request=None):
    """Confirma por correo al cliente la recepción de su solicitud."""
    cliente = solicitud.cliente
    maquinaria = solicitud.unidad.maquinaria
    nombre = _nombre_cliente(cliente)
    asunto = f'Solicitud de alquiler recibida #{solicitud.pk}'
    contenido = (
        f'Hola {nombre},\n\n'
        f'Recibimos tu solicitud para {maquinaria.nombre} '
        f'del {solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y}.\n'
        'Un administrador revisará la disponibilidad y el estado de la solicitud. '
        'Puedes consultar el seguimiento desde Mis alquileres.\n\n'
        'Saludos cordiales,\nEquipo de alquileres'
    )
    html_contenido = _renderizar_html(
        asunto=asunto,
        titulo=f'¡Recibimos tu solicitud #{solicitud.pk}!',
        nombre=nombre,
        parrafos=[
            f'Hemos registrado correctamente tu solicitud de alquiler para {maquinaria.nombre}.',
            'Un administrador revisará la disponibilidad y el estado de la solicitud. Puedes consultar el seguimiento en cualquier momento desde Mis alquileres.',
        ],
        detalles=[
            ('Solicitud', f'#{solicitud.pk}'),
            ('Maquinaria', maquinaria.nombre),
            ('Período', f'{solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y}'),
        ],
        cta_url=_url_mis_alquileres(request),
        tipo='recibida',
    )
    return _enviar_correo(request, cliente.email, asunto, contenido, html_contenido=html_contenido)


def notificar_reprogramacion(solicitud, *, request=None):
    """Notifica al cliente la reprogramación de su solicitud."""
    cliente = solicitud.cliente
    maquinaria = solicitud.unidad.maquinaria
    nombre = _nombre_cliente(cliente)
    asunto = f'Nueva fecha para tu solicitud de alquiler #{solicitud.pk}'
    detalle_pago = (
        f'Completa el pago inicial antes del {solicitud.fecha_limite_pago:%d/%m/%Y %H:%M}; '
        if solicitud.fecha_limite_pago is not None
        else 'Completa el pago inicial cuanto antes; '
    )
    contenido = (
        f'Hola {nombre},\n\n'
        f'La maquinaria {maquinaria.nombre} estará disponible para tu alquiler '
        f'del {solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y}.\n'
        f'{detalle_pago}'
        'debe estar pagado antes de la fecha de inicio.\n\n'
        'Saludos cordiales,\nEquipo de alquileres'
    )
    detalles = [
        ('Solicitud', f'#{solicitud.pk}'),
        ('Maquinaria', maquinaria.nombre),
        ('Nueva fecha', f'{solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y}'),
    ]
    if solicitud.fecha_limite_pago is not None:
        detalles.append(('Límite de pago', f'{solicitud.fecha_limite_pago:%d/%m/%Y %H:%M}'))
    html_contenido = _renderizar_html(
        asunto=asunto,
        titulo=f'Nueva fecha asignada para tu solicitud #{solicitud.pk}',
        nombre=nombre,
        parrafos=[
            f'La maquinaria {maquinaria.nombre} ya cuenta con disponibilidad para atender tu solicitud aplazada.',
        ],
        detalles=detalles,
        nota_destacada=f'{detalle_pago}debe estar pagado antes de la fecha de inicio.',
        cta_url=_url_mis_alquileres(request),
        tipo='reprogramacion',
    )
    return _enviar_correo(request, cliente.email, asunto, contenido, html_contenido=html_contenido)


def notificar_vencimiento(solicitud, enlace, *, request=None):
    """Envía al cliente un aviso de vencimiento del plazo de pago."""
    cliente = solicitud.cliente
    maquinaria = solicitud.unidad.maquinaria
    nombre = _nombre_cliente(cliente)
    asunto = f'Tu solicitud de alquiler vencida #{solicitud.pk}'
    contenido = (
        f'Hola {nombre},\n\n'
        f'El plazo de pago inicial de tu solicitud de {maquinaria.nombre} '
        'terminó. Si todavía te interesa, puedes volver a solicitarla con nuevas fechas '
        'desde Mis alquileres. La disponibilidad se comprobará al enviar la nueva solicitud.\n\n'
        f'Mis alquileres: {enlace}\n\n'
        'Saludos cordiales,\nEquipo de alquileres'
    )
    html_contenido = _renderizar_html(
        asunto=asunto,
        titulo=f'Plazo de pago vencido · Solicitud #{solicitud.pk}',
        nombre=nombre,
        parrafos=[
            f'El plazo de pago inicial de tu solicitud de {maquinaria.nombre} ha terminado.',
            'Si todavía te interesa alquilar esta maquinaria, puedes volver a solicitarla con nuevas fechas desde Mis alquileres. La disponibilidad se comprobará al enviar la nueva solicitud.',
        ],
        detalles=[
            ('Solicitud', f'#{solicitud.pk}'),
            ('Maquinaria', maquinaria.nombre),
            ('Período original', f'{solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y}'),
        ],
        cta_url=enlace,
        cta_texto='Ir a Mis alquileres',
        tipo='vencida',
    )
    return _enviar_correo(request, cliente.email, asunto, contenido, html_contenido=html_contenido)


def notificar_cancelacion_mantenimiento(solicitud, *, request=None):
    """Comunica la cancelación del alquiler por mantenimiento."""
    cliente = solicitud.cliente
    maquinaria = solicitud.unidad.maquinaria
    nombre = _nombre_cliente(cliente)
    asunto = f'Cancelación de tu solicitud de alquiler #{solicitud.pk}'
    contenido = (
        f'Hola {nombre},\n\n'
        f'Tu solicitud de {maquinaria.nombre} fue cancelada porque la unidad '
        'requiere mantenimiento forzado y aún no se ha entregado.\n'
        'Los importes pagados por renta y depósito quedan pendientes de devolución; '
        'contacta al administrador para coordinarla. Puedes consultar el estado en Mis alquileres.\n\n'
        'Puedes solicitar otra maquinaria o realizar una nueva solicitud cuando esta unidad '
        'esté disponible.\n\nSaludos cordiales,\nEquipo de alquileres'
    )
    html_contenido = _renderizar_html(
        asunto=asunto,
        titulo=f'Solicitud cancelada por mantenimiento · #{solicitud.pk}',
        nombre=nombre,
        parrafos=[
            f'Lamentamos informarte que tu solicitud de {maquinaria.nombre} fue cancelada porque la unidad requiere mantenimiento forzado y aún no ha sido entregada.',
            'Puedes solicitar otra maquinaria o realizar una nueva solicitud cuando esta unidad vuelva a estar disponible.',
        ],
        detalles=[
            ('Solicitud', f'#{solicitud.pk}'),
            ('Maquinaria', maquinaria.nombre),
            ('Estado', 'Cancelada por mantenimiento'),
        ],
        nota_destacada='Los importes pagados por renta y depósito quedan pendientes de devolución; contacta al administrador para coordinarla.',
        cta_url=_url_mis_alquileres(request),
        tipo='cancelada',
    )
    return _enviar_correo(request, cliente.email, asunto, contenido, html_contenido=html_contenido)


def notificar_atraso_devolucion(solicitud, *, request=None):
    """Informa al cliente del atraso en la devolución de la unidad."""
    cliente = solicitud.cliente
    maquinaria = solicitud.unidad.maquinaria
    nombre = _nombre_cliente(cliente)
    dias = solicitud.dias_atraso_actual
    monto_mora = 0
    presupuesto = getattr(solicitud, 'presupuesto', None)
    if presupuesto is not None:
        monto_mora = presupuesto.calcular_mora(dias)
    asunto = f'Recordatorio de devolución de maquinaria #{solicitud.pk}'
    contenido = (
        f'Hola {nombre},\n\n'
        f'La devolución de {maquinaria.nombre} presenta {dias} día(s) de atraso. '
        'Comunícate con nosotros y devuelve la unidad cuanto antes.\n'
        f'Mora estimada hasta hoy: RD${monto_mora}.\n\n'
        'Saludos cordiales,\nEquipo de alquileres'
    )
    html_contenido = _renderizar_html(
        asunto=asunto,
        titulo=f'Recordatorio de devolución · Solicitud #{solicitud.pk}',
        nombre=nombre,
        parrafos=[
            f'La devolución de {maquinaria.nombre} presenta {dias} día(s) de atraso.',
            'Por favor, comunícate con nosotros y devuelve la unidad cuanto antes.',
        ],
        detalles=[
            ('Solicitud', f'#{solicitud.pk}'),
            ('Maquinaria', maquinaria.nombre),
            ('Días de atraso', f'{dias} día(s)'),
            ('Mora estimada hasta hoy', f'RD${monto_mora}'),
        ],
        cta_url=_url_mis_alquileres(request),
        tipo='atraso',
    )
    return _enviar_correo(request, cliente.email, asunto, contenido, html_contenido=html_contenido)


def notificar_solicitud_aprobada(solicitud, *, request=None):
    """Comunica al cliente la aprobación y los pasos siguientes de su solicitud."""
    cliente = solicitud.cliente
    maquinaria = solicitud.unidad.maquinaria
    nombre = _nombre_cliente(cliente)
    asunto = f'Solicitud de alquiler aprobada #{solicitud.pk}'
    detalle_pago = (
        f'Completa el pago inicial antes del {solicitud.fecha_limite_pago:%d/%m/%Y %H:%M} '
        'para confirmar tu reserva.'
        if solicitud.fecha_limite_pago is not None
        else 'Completa el pago inicial desde Mis alquileres para confirmar tu reserva.'
    )
    contenido = (
        f'Hola {nombre},\n\n'
        f'Tu solicitud de alquiler para {maquinaria.nombre} '
        f'del {solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y} fue aprobada.\n'
        f'{detalle_pago}\n\n'
        'Saludos cordiales,\nEquipo de alquileres'
    )
    detalles = [
        ('Solicitud', f'#{solicitud.pk}'),
        ('Maquinaria', maquinaria.nombre),
        ('Período', f'{solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y}'),
    ]
    if solicitud.fecha_limite_pago is not None:
        detalles.append(('Límite de pago', f'{solicitud.fecha_limite_pago:%d/%m/%Y %H:%M}'))
    html_contenido = _renderizar_html(
        asunto=asunto,
        titulo=f'¡Tu solicitud #{solicitud.pk} fue aprobada!',
        nombre=nombre,
        parrafos=[
            f'Tu solicitud de alquiler para {maquinaria.nombre} ha sido aprobada.',
            'Puedes revisar el presupuesto y completar el pago inicial directamente desde Mis alquileres.',
        ],
        detalles=detalles,
        nota_destacada=detalle_pago,
        cta_url=_url_mis_alquileres(request),
        tipo='aprobada',
    )
    return _enviar_correo(request, cliente.email, asunto, contenido, html_contenido=html_contenido)


def notificar_solicitud_rechazada(solicitud, *, request=None):
    """Comunica al cliente el rechazo y su motivo."""
    cliente = solicitud.cliente
    maquinaria = solicitud.unidad.maquinaria
    nombre = _nombre_cliente(cliente)
    motivo = (solicitud.motivo_rechazo or '').strip()
    asunto = f'Solicitud de alquiler rechazada #{solicitud.pk}'
    texto_motivo = f'\nMotivo: {motivo}\n' if motivo else '\n'
    contenido = (
        f'Hola {nombre},\n\n'
        f'Lamentamos informarte que tu solicitud de alquiler para {maquinaria.nombre} '
        f'del {solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y} fue rechazada.'
        f'{texto_motivo}\n'
        'Puedes consultar otras maquinarias disponibles o realizar una nueva solicitud desde Mis alquileres.\n\n'
        'Saludos cordiales,\nEquipo de alquileres'
    )
    detalles = [
        ('Solicitud', f'#{solicitud.pk}'),
        ('Maquinaria', maquinaria.nombre),
        ('Período solicitado', f'{solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y}'),
    ]
    if motivo:
        detalles.append(('Motivo', motivo))
    html_contenido = _renderizar_html(
        asunto=asunto,
        titulo=f'Tu solicitud #{solicitud.pk} no pudo ser aprobada',
        nombre=nombre,
        parrafos=[
            f'Lamentamos informarte que tu solicitud de alquiler para {maquinaria.nombre} fue rechazada.',
            'Puedes consultar otras maquinarias disponibles o realizar una nueva solicitud cuando lo necesites.',
        ],
        detalles=detalles,
        cta_url=_url_mis_alquileres(request),
        cta_texto='Ir a Mis alquileres',
        tipo='rechazada',
    )
    return _enviar_correo(request, cliente.email, asunto, contenido, html_contenido=html_contenido)
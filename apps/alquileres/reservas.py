from datetime import timedelta
from django.db import transaction
from django.db.models import F, Q, Sum, Value, PositiveBigIntegerField
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.ventas.models import PresupuestoAlquiler
from .bloqueos import bloquear_unidad
from .models import SolicitudAlquiler


def pago_inicial_completo(solicitud):
    """Indica si se han pagado íntegramente la renta y el depósito iniciales."""
    try:
        presupuesto = solicitud.presupuesto
    except PresupuestoAlquiler.DoesNotExist:
        return False

    return (
        presupuesto.renta_pendiente == 0 and presupuesto.deposito_pendiente == 0
    )


def anotar_pagos_iniciales(queryset):
    """Anota en las solicitudes los importes recibidos por renta y depósito."""
    cero = Value(
        0,
        output_field=PositiveBigIntegerField(),
    )
    return queryset.annotate(
        renta_recibida=Coalesce(
            Sum(
                'presupuesto__pagos__monto',
                filter=Q(presupuesto__pagos__concepto='renta'),
            ),
            cero,
        ),
        deposito_recibido=Coalesce(
            Sum(
                'presupuesto__pagos__monto',
                filter=Q(presupuesto__pagos__concepto='deposito'),
            ),
            cero,
        ),
    )


def solicitudes_con_pago_inicial_completo(queryset=None):
    """Filtra solicitudes cuya renta y depósito iniciales están pagados."""
    if queryset is None:
        queryset = SolicitudAlquiler.objects.all()
    return anotar_pagos_iniciales(queryset).filter(
        renta_recibida__gte=F('presupuesto__importe_renta'),
        deposito_recibido__gte=F('presupuesto__deposito_garantia'),
    )


def reservas_confirmadas():
    """Consulta reservas confirmadas, incluidos pagos y entregas históricos."""
    return anotar_pagos_iniciales(
        SolicitudAlquiler.objects.filter(
            estado='Aprobada',
            fecha_retorno__isnull=True,
        )
    ).filter(
        Q(fecha_confirmacion__isnull=False) | Q(fecha_salida__isnull=False)
        | Q(renta_recibida__gte=F('presupuesto__importe_renta'), deposito_recibido__gte=F('presupuesto__deposito_garantia'))
    )


def cruces_confirmados(unidad_id, inicio, fin, *, excluir=None):
    """Busca reservas confirmadas de la unidad que se solapan con el intervalo."""
    return reservas_confirmadas().filter(
        unidad_id=unidad_id, fecha_inicio__lte=fin, fecha_fin__gte=inicio,
    ).exclude(pk=excluir)


def solicitudes_afectadas(solicitud):
    """Busca solicitudes de la unidad que pueden verse afectadas por una reserva."""
    limite = timezone.now() - timedelta(days=SolicitudAlquiler.PLAZO_PAGO_DIAS)
    return SolicitudAlquiler.objects.filter(
        Q(estado='Pendiente') | Q(estado='Aprobada', fecha_revision__gt=limite)
        | Q(estado='Aprobada', fecha_revision__isnull=True),
        unidad_id=solicitud.unidad_id,
        fecha_aviso_disponibilidad__isnull=True,
        fecha_retorno__isnull=True, fecha_inicio__lte=solicitud.fecha_fin,
        fecha_fin__gte=solicitud.fecha_inicio,
    ).exclude(pk=solicitud.pk).exclude(pk__in=reservas_confirmadas().values('pk')).order_by('pk')


def periodos_ocupados(unidad_id):
    """Devuelve los intervalos ocupados de una unidad con fechas en formato ISO."""
    return [dict(inicio=s.fecha_inicio.isoformat(), fin=s.fecha_fin.isoformat())
            for s in reservas_confirmadas().filter(unidad_id=unidad_id).order_by('fecha_inicio')]


def puede_aprobar_reserva(solicitud, unidad):
    """Comprueba disponibilidad y condiciones de la unidad para aprobar la reserva."""
    if not unidad.activo or not unidad.maquinaria.activo:
        return False
    if unidad.estado not in ('Disponible', 'Alquilado'):
        return False
    if solicitud.fecha_salida is not None:
        return False

    return not cruces_confirmados(unidad.pk, solicitud.fecha_inicio, solicitud.fecha_fin, excluir=solicitud.pk).exists()


def liberar_unidad_si_no_reservada(unidad, solicitud_id):
    """Libera una unidad alquilada si no tiene otra reserva confirmada."""
    if unidad.estado != 'Alquilado':
        return False

    otra_reserva = reservas_confirmadas().filter(unidad=unidad).exclude(pk=solicitud_id).exists()
    if otra_reserva:
        return False

    unidad.estado = 'Disponible'
    unidad.save(update_fields=['estado'])
    return True


def programar_siguiente_solicitud_aplazada(unidad, fecha_disponible, *, actor=None, request=None):
    """Programa y avisa la siguiente solicitud aplazada para la unidad disponible."""
    solicitud = SolicitudAlquiler.objects.select_for_update().filter(
        unidad=unidad,
        estado='Pendiente',
        aplazada=True,
        fecha_aviso_disponibilidad__isnull=False,
        fecha_retorno__isnull=True,
        cliente__is_active=True,
    ).order_by('fecha_aviso_disponibilidad', 'fecha_creacion', 'pk').first()
    if solicitud is None:
        return None

    fecha_base = timezone.localdate(fecha_disponible) + timedelta(
        days=SolicitudAlquiler.PLAZO_PAGO_DIAS + 1,
    )
    duracion = solicitud.fecha_fin - solicitud.fecha_inicio
    fecha_inicio = fecha_base
    while True:
        fecha_fin = fecha_inicio + duracion
        conflicto = cruces_confirmados(unidad.pk, fecha_inicio, fecha_fin).order_by(
            'fecha_fin', 'pk',
        ).first()
        if conflicto is None:
            break
        fecha_inicio = conflicto.fecha_fin + timedelta(days=1)

    ahora = timezone.now()
    solicitud.fecha_inicio = fecha_inicio
    solicitud.fecha_fin = fecha_fin
    solicitud.estado = 'Aprobada'
    solicitud.fecha_revision = ahora
    solicitud.revisado_por = actor
    solicitud.motivo_disponibilidad = ''
    solicitud.fecha_aviso_disponibilidad = None
    solicitud.save(update_fields=[
        'fecha_inicio', 'fecha_fin', 'estado', 'fecha_revision',
        'revisado_por', 'motivo_disponibilidad', 'fecha_aviso_disponibilidad',
    ])

    from .notificaciones import notificar_reprogramacion
    transaction.on_commit(lambda: notificar_reprogramacion(solicitud, request=request))
    return solicitud


def expirar_solicitud_si_corresponde(solicitud_id, *, ahora=None):
    """Vence una solicitud impaga y libera la unidad si no tiene otra reserva."""
    ahora = ahora or timezone.now()
    unidad_id = SolicitudAlquiler.objects.filter(
        pk=solicitud_id,
    ).values_list('unidad_id', flat=True).first()
    if unidad_id is None:
        return False

    with transaction.atomic():
        unidad = bloquear_unidad(pk=unidad_id)
        solicitud = SolicitudAlquiler.objects.select_for_update().filter(
            pk=solicitud_id,
        ).first()
        if solicitud is None or solicitud.unidad_id != unidad.pk:
            return False
        if (
            solicitud.estado != 'Aprobada'
            or solicitud.fecha_salida is not None
            or solicitud.fecha_limite_pago is None
            or solicitud.fecha_limite_pago > ahora
            or pago_inicial_completo(solicitud)
        ):
            return False

        solicitud.estado = 'Vencida'
        solicitud.save(update_fields=['estado'])
        liberar_unidad_si_no_reservada(unidad, solicitud.pk)
        programar_siguiente_solicitud_aplazada(unidad, ahora)
        return True


def expirar_solicitudes_vencidas(*, ahora=None):
    """Procesa las solicitudes aprobadas con plazo de pago vencido."""
    ahora = ahora or timezone.now()
    limite = ahora - timedelta(days=SolicitudAlquiler.PLAZO_PAGO_DIAS)
    ids = list(SolicitudAlquiler.objects.filter(
        estado='Aprobada',
        fecha_revision__isnull=False,
        fecha_revision__lte=limite,
        fecha_salida__isnull=True,
    ).order_by('fecha_revision', 'pk').values_list('pk', flat=True))
    return sum(
        expirar_solicitud_si_corresponde(solicitud_id, ahora=ahora)
        for solicitud_id in ids
    )

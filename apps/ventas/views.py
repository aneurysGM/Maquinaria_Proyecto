from functools import partial

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.generic import DetailView, ListView

from apps.alquileres.reservas import expirar_solicitud_si_corresponde, puede_aprobar_reserva, solicitudes_afectadas
from apps.alquileres.bloqueos import bloquear_unidad
from apps.alquileres.models import SolicitudAlquiler
from apps.alquileres.notificaciones import notificar_indisponibilidad
from apps.inventario.models import Unidad
from .forms import (
    ComprobantesAdicionalesForm,
    ComprobanteReemplazoForm,
    MotivosReservaForm,
    PagoAlquilerForm,
    ReembolsoDepositoForm,
    ReembolsoRentaForm,
    RevisionTransferenciaForm,
    TransferenciaPagoForm,
)
from .models import (
    ComprobanteTransferencia,
    CuentaBancariaEmpresa,
    PagoAlquiler,
    PresupuestoAlquiler,
    ReembolsoDeposito,
    TransferenciaPago,
)
from .consultas import presupuestos_con_pago_vencido


class AdministradorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = 'cuentas:login'

    def test_func(self):
        """Comprueba que el usuario sea administrador."""
        return self.request.user.es_administrador


class PresupuestoListaView(AdministradorRequiredMixin, ListView):
    model = PresupuestoAlquiler
    template_name = 'ventas/presupuesto_lista.html'
    context_object_name = 'presupuestos'
    paginate_by = 25

    def get_queryset(self):
        """Obtiene los presupuestos y filtra los de pago vencido si se solicita."""
        if self.request.GET.get('vencidos') == '1':
            return presupuestos_con_pago_vencido()
        return PresupuestoAlquiler.objects.select_related(
            'solicitud__cliente',
            'solicitud__unidad__maquinaria',
        ).prefetch_related('pagos')


class PresupuestoDetalleView(LoginRequiredMixin, DetailView):
    model = PresupuestoAlquiler
    template_name = 'ventas/presupuesto_detalle.html'
    context_object_name = 'presupuesto'
    pk_url_kwarg = 'presupuesto_id'

    def get_queryset(self):
        """Restringe los presupuestos visibles según el rol y titularidad."""
        queryset = PresupuestoAlquiler.objects.select_related(
            'solicitud__cliente',
            'solicitud__unidad__maquinaria__categoria',
        ).prefetch_related(
            'pagos__registrado_por',
            'transferencias__comprobantes',
            'transferencias__cliente',
            'transferencias__revisado_por',
        )
        if self.request.user.es_administrador:
            return queryset
        if self.request.user.es_cliente:
            return queryset.filter(solicitud__cliente=self.request.user)
        return queryset.none()

    def get_context_data(self, **kwargs):
        """Prepara formularios y datos de pagos y transferencias para el detalle."""
        context = super().get_context_data(**kwargs)
        context.setdefault('pago_form', PagoAlquilerForm())
        context.setdefault('reembolso_form', ReembolsoDepositoForm())
        context.setdefault('reembolso_renta_form', ReembolsoRentaForm(prefix='renta'))
        solicitud = self.object.solicitud
        context.setdefault('transferencia_form', TransferenciaPagoForm(presupuesto=self.object))
        context.setdefault('comprobantes_adicionales_form', ComprobantesAdicionalesForm())
        context.setdefault('revision_transferencia_form', RevisionTransferenciaForm())
        context['cuenta_bancaria'] = CuentaBancariaEmpresa.objects.first()
        context['transferencia_pendiente'] = self.object.transferencias.filter(
            estado='pendiente'
        ).first()
        context['renta_pendiente_transferencia'] = self.object.renta_pendiente
        context['deposito_pendiente_transferencia'] = self.object.deposito_pendiente
        context['puede_transferir'] = (
            self.request.user.es_cliente
            and not self.request.user.es_administrador
            and solicitud.cliente_id == self.request.user.pk
            and solicitud.estado == 'Aprobada'
            and (
                self.object.renta_pendiente > 0
                or self.object.deposito_pendiente > 0
            )
            and context['transferencia_pendiente'] is None
        )
        context['mora_estimada'] = self.object.calcular_mora(
            solicitud.dias_atraso_actual
        )
        if self.request.user.es_administrador:
            afectadas = list(solicitudes_afectadas(solicitud)) if not solicitud.pago_inicial_completo else []
            motivos = context.setdefault('motivos_form', MotivosReservaForm(afectadas, self.request.POST if self.request.method == 'POST' else None))
            context['afectadas'] = [(s, motivos[f'motivo_{s.pk}']) for s in afectadas]
            context['revision_reserva'] = signing.dumps(datos_revision(solicitud, afectadas), salt='confirmar-reserva')
        return context


def datos_revision(solicitud, afectadas):
    """Serializa los datos relevantes de la solicitud para revisar la reserva."""
    return {
        'solicitud': solicitud.pk, 'unidad': solicitud.unidad_id,
        'inicio': solicitud.fecha_inicio.isoformat(), 'fin': solicitud.fecha_fin.isoformat(),
        'afectadas': [[s.pk, s.fecha_inicio.isoformat(), s.fecha_fin.isoformat(), s.estado] for s in afectadas],
    }


def mostrar_pago(request, presupuesto_id, form):
    """Renderiza el detalle del presupuesto con el formulario de pago indicado."""
    vista = PresupuestoDetalleView()
    vista.setup(request, presupuesto_id=presupuesto_id)
    vista.object = vista.get_object()
    extras = {'pago_form': form}
    return vista.render_to_response(vista.get_context_data(**extras))


def _bloquear_presupuesto_reembolso(presupuesto_id):
    """Bloquea unidad, solicitud y presupuesto antes de procesar un reembolso."""
    referencia = SolicitudAlquiler.objects.filter(presupuesto__pk=presupuesto_id).values('unidad_id')
    try:
        bloquear_unidad(pk__in=referencia)
    except Unidad.DoesNotExist:
        raise Http404('Presupuesto no encontrado.')
    solicitud = get_object_or_404(
        SolicitudAlquiler.objects.select_for_update(), presupuesto__pk=presupuesto_id,
    )
    presupuesto = get_object_or_404(PresupuestoAlquiler.objects.select_for_update(), pk=presupuesto_id)
    presupuesto.solicitud = solicitud
    return presupuesto


@login_required
@transaction.atomic
def transferencia_enviar(request, presupuesto_id):
    """Recibe del cliente una transferencia con sus comprobantes para revisión."""
    if not request.user.es_cliente or request.user.es_administrador:
        raise PermissionDenied('Solo el cliente puede enviar comprobantes de transferencia.')
    if request.method != 'POST':
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto_id)

    presupuesto = get_object_or_404(
        PresupuestoAlquiler.objects.select_for_update().select_related('solicitud'),
        pk=presupuesto_id,
        solicitud__cliente=request.user,
    )
    solicitud = presupuesto.solicitud
    if solicitud.estado != 'Aprobada':
        messages.error(
            request,
            'La transferencia solo está disponible después de aprobar tu solicitud.',
        )
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)
    if presupuesto.transferencias.filter(estado='pendiente').exists():
        messages.error(
            request,
            'Ya tienes una transferencia pendiente de revisión. Espera la respuesta del administrador.',
        )
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)

    form = TransferenciaPagoForm(
        request.POST,
        request.FILES,
        presupuesto=presupuesto,
    )
    if not form.is_valid():
        vista = PresupuestoDetalleView()
        vista.setup(request, presupuesto_id=presupuesto.pk)
        vista.object = vista.get_object()
        return vista.render_to_response(
            vista.get_context_data(transferencia_form=form)
        )

    transferencia = form.save(commit=False)
    transferencia.presupuesto = presupuesto
    transferencia.cliente = request.user
    concepto = form.cleaned_data['concepto']
    pagos_separados = (
        concepto in ('renta', 'deposito')
        and presupuesto.renta_pendiente
        and presupuesto.deposito_pendiente
    )
    transferencia.monto_renta = presupuesto.renta_pendiente if (
        concepto in ('total', 'renta') or pagos_separados
    ) else 0
    transferencia.monto_deposito = presupuesto.deposito_pendiente if (
        concepto in ('total', 'deposito') or pagos_separados
    ) else 0
    if pagos_separados:
        transferencia.concepto = TransferenciaPago.CONCEPTO_TOTAL
    transferencia.monto = (
        transferencia.monto_renta + transferencia.monto_deposito
    )
    if transferencia.monto <= 0:
        messages.info(request, 'Este presupuesto no tiene saldo pendiente.')
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)
    transferencia.save()
    for imagen in form.cleaned_data['comprobantes']:
        ComprobanteTransferencia.objects.create(
            transferencia=transferencia,
            concepto=concepto,
            imagen=imagen,
        )
    concepto_adicional = (
        'deposito' if concepto == 'renta' else 'renta'
    )
    for imagen in form.cleaned_data.get('comprobantes_adicionales') or []:
        ComprobanteTransferencia.objects.create(
            transferencia=transferencia,
            concepto=concepto_adicional if pagos_separados else concepto,
            imagen=imagen,
        )
    messages.success(
        request,
        'Transferencia enviada. En un plazo de 24 horas el administrador confirmará el pago realizado.',
    )
    return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)


@login_required
@transaction.atomic
def transferencia_comprobantes_agregar(request, transferencia_id):
    """Añade comprobantes del cliente a una transferencia pendiente."""
    if not request.user.es_cliente or request.user.es_administrador:
        raise PermissionDenied('Solo el cliente puede agregar comprobantes.')
    if request.method != 'POST':
        return redirect('ventas:presupuesto_lista')

    transferencia = get_object_or_404(
        TransferenciaPago.objects.select_for_update(),
        pk=transferencia_id,
        cliente=request.user,
        estado='pendiente',
        presupuesto__solicitud__cliente=request.user,
    )
    form = ComprobantesAdicionalesForm(request.POST, request.FILES)
    if form.is_valid():
        disponibles = 5 - transferencia.comprobantes.count()
        nuevos = form.cleaned_data['comprobantes']
        if disponibles <= 0:
            messages.error(request, 'Ya alcanzaste el máximo de 5 comprobantes.')
        elif len(nuevos) > disponibles:
            messages.error(
                request,
                f'Solo puedes agregar {disponibles} comprobante(s) más.',
            )
        else:
            for imagen in nuevos:
                ComprobanteTransferencia.objects.create(
                    transferencia=transferencia,
                    concepto=transferencia.concepto
                    if transferencia.concepto in ('renta', 'deposito')
                    else 'total',
                    imagen=imagen,
                )
            messages.success(
                request,
                'Los comprobantes adicionales se agregaron correctamente.',
            )
    else:
        messages.error(
            request,
            '; '.join(
                str(error)
                for errores in form.errors.values()
                for error in errores
            ),
        )
    return redirect(
        'ventas:presupuesto_detalle',
        presupuesto_id=transferencia.presupuesto_id,
    )


@login_required
@transaction.atomic
def comprobante_reemplazar(request, comprobante_id):
    """Permite reemplazar un comprobante de una transferencia pendiente o rechazada."""
    if not request.user.es_cliente or request.user.es_administrador:
        raise PermissionDenied('Solo el cliente puede reemplazar sus comprobantes.')
    if request.method != 'POST':
        return redirect('ventas:presupuesto_lista')

    comprobante = get_object_or_404(
        ComprobanteTransferencia.objects.select_for_update().select_related(
            'transferencia'
        ),
        pk=comprobante_id,
        transferencia__cliente=request.user,
        transferencia__presupuesto__solicitud__cliente=request.user,
    )
    transferencia = comprobante.transferencia
    if transferencia.estado not in ('pendiente', 'rechazada'):
        messages.error(
            request,
            'No se puede modificar un comprobante de una transferencia ya aprobada.',
        )
        return redirect(
            'ventas:presupuesto_detalle',
            presupuesto_id=transferencia.presupuesto_id,
        )

    form = ComprobanteReemplazoForm(request.POST, request.FILES)
    if form.is_valid():
        nueva_imagen = form.cleaned_data['imagen']
        archivo_anterior = comprobante.imagen
        concepto = comprobante.concepto
        comprobante.imagen = nueva_imagen
        comprobante.save(update_fields=['imagen'])
        if archivo_anterior:
            archivo_anterior.delete(save=False)
        if transferencia.estado == 'rechazada':
            transferencia.estado = 'pendiente'
            transferencia.observacion = ''
            transferencia.revisado_por = None
            transferencia.revisado_en = None
            transferencia.save(update_fields=[
                'estado',
                'observacion',
                'revisado_por',
                'revisado_en',
            ])
        messages.success(
            request,
            f'El comprobante de {concepto} se reemplazó correctamente y quedó listo para revisión.',
        )
    else:
        messages.error(
            request,
            '; '.join(
                str(error)
                for errores in form.errors.values()
                for error in errores
            ),
        )
    return redirect(
        'ventas:presupuesto_detalle',
        presupuesto_id=transferencia.presupuesto_id,
    )


@login_required
def transferencia_rechazar(request, transferencia_id):
    """Permite al administrador rechazar una transferencia con observaciones."""
    if not request.user.es_administrador:
        raise PermissionDenied('Solo el administrador puede revisar transferencias.')
    if request.method != 'POST':
        return redirect('ventas:presupuesto_lista')

    with transaction.atomic():
        transferencia = get_object_or_404(
            TransferenciaPago.objects.select_for_update().select_related(
                'presupuesto__solicitud'
            ),
            pk=transferencia_id,
        )
        if transferencia.estado != 'pendiente':
            messages.error(request, 'Esta transferencia ya fue revisada.')
            return redirect(
                'ventas:presupuesto_detalle',
                presupuesto_id=transferencia.presupuesto_id,
            )
        form = RevisionTransferenciaForm(request.POST)
        if not form.is_valid() or not form.cleaned_data.get('observacion'):
            messages.error(
                request,
                'Indica una observación para que el cliente pueda corregir los comprobantes.',
            )
            return redirect(
                'ventas:presupuesto_detalle',
                presupuesto_id=transferencia.presupuesto_id,
            )
        transferencia.estado = 'rechazada'
        transferencia.observacion = form.cleaned_data['observacion']
        transferencia.revisado_por = request.user
        transferencia.revisado_en = timezone.now()
        transferencia.save(update_fields=[
            'estado', 'observacion', 'revisado_por', 'revisado_en',
        ])

    messages.warning(
        request,
        'La transferencia fue observada. El cliente puede enviar nuevamente sus comprobantes.',
    )
    return redirect(
        'ventas:presupuesto_detalle',
        presupuesto_id=transferencia.presupuesto_id,
    )


@login_required
def transferencia_aprobar(request, transferencia_id):
    """Aprueba la transferencia, registra pagos y procesa la reserva afectada."""
    if not request.user.es_administrador:
        raise PermissionDenied('Solo el administrador puede aprobar transferencias.')
    if request.method != 'POST':
        return redirect('ventas:presupuesto_lista')

    motivo_error = None
    transferencia_presupuesto_id = None
    try:
        with transaction.atomic():
            transferencia = get_object_or_404(
                TransferenciaPago.objects.select_for_update(),
                pk=transferencia_id,
            )
            transferencia_presupuesto_id = transferencia.presupuesto_id
            referencia = SolicitudAlquiler.objects.filter(
                presupuesto__pk=transferencia.presupuesto_id
            ).values('unidad_id')
            try:
                unidad = bloquear_unidad(pk__in=referencia)
            except Unidad.DoesNotExist:
                raise Http404('Presupuesto no encontrado.')
            solicitud = get_object_or_404(
                SolicitudAlquiler.objects.select_for_update(),
                presupuesto__pk=transferencia.presupuesto_id,
            )
            presupuesto = get_object_or_404(
                PresupuestoAlquiler.objects.select_for_update(),
                pk=transferencia.presupuesto_id,
            )
            presupuesto.solicitud = solicitud
            transferencia.presupuesto = presupuesto
            if transferencia.estado != 'pendiente':
                messages.error(request, 'Esta transferencia ya fue revisada.')
                return redirect(
                    'ventas:presupuesto_detalle',
                    presupuesto_id=transferencia.presupuesto_id,
                )
            expirar_solicitud_si_corresponde(solicitud.pk)
            solicitud.refresh_from_db()
            if solicitud.estado != 'Aprobada':
                raise ValidationError(
                    'Solo se pueden confirmar transferencias de solicitudes aprobadas y vigentes.'
                )

            if (
                transferencia.monto_renta > presupuesto.renta_pendiente
                or transferencia.monto_deposito > presupuesto.deposito_pendiente
            ):
                raise ValidationError(
                    'El saldo cambió después de enviar la transferencia. El cliente debe enviar un nuevo comprobante.'
                )
            pagos_transferencia = []
            if transferencia.monto_renta:
                pagos_transferencia.append(PagoAlquiler(
                    presupuesto=presupuesto,
                    concepto='renta',
                    monto=transferencia.monto_renta,
                    metodo='transferencia',
                    referencia=transferencia.referencia,
                    registrado_por=request.user,
                ))
            if transferencia.monto_deposito:
                pagos_transferencia.append(PagoAlquiler(
                    presupuesto=presupuesto,
                    concepto='deposito',
                    monto=transferencia.monto_deposito,
                    metodo='transferencia',
                    referencia=transferencia.referencia,
                    registrado_por=request.user,
                ))
            for pago in pagos_transferencia:
                pago.full_clean()
            confirma = (
                not solicitud.pago_inicial_completo
                and presupuesto.renta_pendiente <= transferencia.monto_renta
                and presupuesto.deposito_pendiente <= transferencia.monto_deposito
            )
            afectadas = []
            motivos = None
            if confirma:
                if not puede_aprobar_reserva(solicitud, unidad):
                    raise ValidationError(
                        'La unidad ya no está disponible en estas fechas. No se confirmó la transferencia.'
                    )
                afectadas = list(solicitudes_afectadas(solicitud))
                motivos = MotivosReservaForm(afectadas, request.POST)
                try:
                    revision = signing.loads(
                        request.POST.get('revision_reserva', ''),
                        salt='confirmar-reserva',
                    )
                except signing.BadSignature:
                    revision = None
                if revision != datos_revision(solicitud, afectadas):
                    raise ValidationError(
                        'La disponibilidad cambió. Revisa nuevamente la transferencia antes de aprobarla.'
                    )
                if not motivos.is_valid():
                    raise ValidationError(
                        'Escribe un motivo para cada solicitud afectada.'
                    )

            for pago in pagos_transferencia:
                pago.save()
            transferencia.estado = 'aprobada'
            transferencia.revisado_por = request.user
            transferencia.revisado_en = timezone.now()
            transferencia.pago = pagos_transferencia[0]
            pago_deposito = next(
                (
                    pago
                    for pago in pagos_transferencia
                    if pago.concepto == 'deposito'
                ),
                None,
            )
            if len(pagos_transferencia) > 1:
                transferencia.pago_deposito = pago_deposito
            transferencia.save(update_fields=[
                'estado',
                'revisado_por',
                'revisado_en',
                'pago',
                'pago_deposito',
            ])
            if confirma:
                ahora = timezone.now()
                solicitud.fecha_confirmacion = ahora
                solicitud.save(update_fields=['fecha_confirmacion'])
                unidad.estado = 'Alquilado'
                unidad.save(update_fields=['estado'])
                for afectada in afectadas:
                    motivo = motivos.cleaned_data[f'motivo_{afectada.pk}'].strip()
                    afectada.motivo_disponibilidad = motivo
                    afectada.fecha_aviso_disponibilidad = ahora
                    afectada.aplazada = False
                    afectada.revisado_por = request.user
                    afectada.fecha_revision = ahora
                    afectada.save(update_fields=[
                        'motivo_disponibilidad',
                        'fecha_aviso_disponibilidad',
                        'aplazada',
                        'revisado_por',
                        'fecha_revision',
                    ])
                    transaction.on_commit(partial(
                        notificar_indisponibilidad,
                        afectada,
                        motivo,
                        request=request,
                    ))
    except ValidationError as error:
        motivo_error = ' '.join(error.messages)

    if motivo_error:
        messages.error(request, motivo_error)
    else:
        if confirma:
            messages.success(
                request,
                'La transferencia se confirmó. La renta y el depósito quedaron pagados.',
            )
        else:
            faltante = (
                'el depósito'
                if presupuesto.deposito_pendiente
                else 'la renta'
            )
            messages.success(
                request,
                f'El pago parcial se confirmó. Aún falta {faltante}; '
                'el cliente puede enviar su comprobante.',
            )
    return redirect(
        'ventas:presupuesto_detalle',
        presupuesto_id=transferencia_presupuesto_id,
    )


@login_required
def pago_registrar(request, presupuesto_id):
    """Registra un pago administrativo y procesa la reserva cuando corresponde."""
    if not request.user.es_administrador:
        raise PermissionDenied('Solo los administradores pueden registrar pagos.')
    if request.method != 'POST':
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto_id)

    form = PagoAlquilerForm(request.POST)
    if not form.is_valid():
        return mostrar_pago(request, presupuesto_id, form)
    motivos = None
    try:
        with transaction.atomic():
            # Siempre unidad -> solicitud -> presupuesto, igual que entregas y retornos.
            referencia = SolicitudAlquiler.objects.filter(presupuesto__pk=presupuesto_id).values('unidad_id')
            try:
                unidad = bloquear_unidad(pk__in=referencia)
            except Unidad.DoesNotExist:
                raise Http404('Presupuesto no encontrado.')
            solicitud = get_object_or_404(SolicitudAlquiler.objects.select_for_update(), presupuesto__pk=presupuesto_id)
            expirar_solicitud_si_corresponde(solicitud.pk)
            solicitud.refresh_from_db()
            presupuesto = get_object_or_404(PresupuestoAlquiler.objects.select_for_update(), pk=presupuesto_id)
            presupuesto.solicitud = solicitud
            if solicitud.estado != 'Aprobada':
                messages.error(request, 'Solo se pueden registrar pagos de solicitudes aprobadas y vigentes.')
                return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto_id)

            pago = form.save(commit=False)
            pago.presupuesto = presupuesto
            pago.registrado_por = request.user
            pago.full_clean()
            confirma = not solicitud.pago_inicial_completo and (
                presupuesto.renta_pendiente <= (pago.monto if pago.concepto == 'renta' else 0)
                and presupuesto.deposito_pendiente <= (pago.monto if pago.concepto == 'deposito' else 0)
            )
            if confirma:
                if not puede_aprobar_reserva(solicitud, unidad):
                    raise ValidationError('La unidad ya no está disponible en estas fechas. Revisa la reserva antes de guardar.')
                afectadas = list(solicitudes_afectadas(solicitud))
                motivos = MotivosReservaForm(afectadas, request.POST)
                try:
                    revision = signing.loads(request.POST.get('revision_reserva', ''), salt='confirmar-reserva')
                except signing.BadSignature:
                    revision = None
                if revision != datos_revision(solicitud, afectadas):
                    raise ValidationError('Cambió la lista de solicitudes afectadas o falta su revisión. Revisa el formulario antes de confirmar el pago y la reserva.')
                if not motivos.is_valid():
                    raise ValidationError('Escribe un motivo para cada solicitud afectada antes de confirmar el pago y la reserva.')
            pago.save()
            if confirma:
                ahora = timezone.now()
                solicitud.fecha_confirmacion = ahora
                solicitud.save(update_fields=['fecha_confirmacion'])
                unidad.estado = 'Alquilado'
                unidad.save(update_fields=['estado'])
                for afectada in afectadas:
                    motivo = motivos.cleaned_data[f'motivo_{afectada.pk}'].strip()
                    afectada.motivo_disponibilidad = motivo
                    afectada.fecha_aviso_disponibilidad = ahora
                    afectada.aplazada = False
                    afectada.revisado_por = request.user
                    afectada.fecha_revision = ahora
                    afectada.save(update_fields=[
                        'motivo_disponibilidad', 'fecha_aviso_disponibilidad',
                        'aplazada', 'revisado_por', 'fecha_revision',
                    ])
                    transaction.on_commit(partial(
                        notificar_indisponibilidad, afectada, motivo, request=request,
                    ))
        mensaje = 'El pago y la reserva se confirmaron correctamente.' if confirma else 'El pago se registró correctamente.'
        if confirma and afectadas:
            mensaje += ' Las solicitudes afectadas siguen vigentes y se notificaron a sus clientes.'
        messages.success(request, mensaje)
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto_id)
    except ValidationError as error:
        for mensaje in error.messages:
            form.add_error(None, mensaje)
    except DatabaseError:
        messages.error(request, 'No se guardaron cambios. Otra operación pudo cambiar la disponibilidad; revisa el formulario e inténtalo de nuevo.')
        # No volver a consultar mientras la confirmación concurrente conserva el bloqueo.
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto_id)
    return mostrar_pago(request, presupuesto_id, form)


@login_required
@transaction.atomic
def reembolso_registrar(request, presupuesto_id):
    """Registra un reembolso de depósito para el presupuesto."""
    if not request.user.es_administrador:
        raise PermissionDenied(
            'Solo los administradores pueden registrar reembolsos.'
        )
    if request.method != 'POST':
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto_id)

    presupuesto = _bloquear_presupuesto_reembolso(presupuesto_id)
    if not presupuesto.solicitud.fecha_retorno and not (
        presupuesto.solicitud.estado == 'Cancelada'
        and presupuesto.solicitud.cancelada_por_mantenimiento
        and presupuesto.solicitud.fecha_salida is None
    ):
        messages.error(
            request,
            'El depósito solo se puede devolver después de registrar el retorno.',
        )
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)
    form = ReembolsoDepositoForm(request.POST)
    if form.is_valid():
        reembolso = form.save(commit=False)
        reembolso.presupuesto = presupuesto
        reembolso.registrado_por = request.user
        try:
            reembolso.save()
        except ValidationError as error:
            for mensaje in error.messages:
                form.add_error(None, mensaje)
        else:
            messages.success(request, 'El reembolso del depósito se registró correctamente.')
            return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)

    mensajes = '; '.join(
        error
        for errores in form.errors.values()
        for error in errores
    )
    messages.error(request, mensajes)
    return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)


@login_required
@transaction.atomic
def reembolso_renta_registrar(request, presupuesto_id):
    """Registra un reembolso de renta para el presupuesto."""
    if not request.user.es_administrador:
        raise PermissionDenied('Solo los administradores pueden registrar reembolsos.')
    if request.method != 'POST':
        return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto_id)
    presupuesto = _bloquear_presupuesto_reembolso(presupuesto_id)
    form = ReembolsoRentaForm(request.POST, prefix='renta')
    if form.is_valid():
        reembolso = form.save(commit=False)
        reembolso.presupuesto = presupuesto
        reembolso.registrado_por = request.user
        try:
            reembolso.save()
        except ValidationError as error:
            for mensaje in error.messages:
                form.add_error(None, mensaje)
        else:
            messages.success(request, 'El reembolso de la renta se registró correctamente.')
            return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)
    messages.error(request, '; '.join(error for errores in form.errors.values() for error in errores))
    return redirect('ventas:presupuesto_detalle', presupuesto_id=presupuesto.pk)

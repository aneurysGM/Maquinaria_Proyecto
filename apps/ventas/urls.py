from django.urls import path

from . import views


app_name = 'ventas'

urlpatterns = [
    path('', views.PresupuestoListaView.as_view(), name='presupuesto_lista'),
    path(
        'presupuestos/<int:presupuesto_id>/',
        views.PresupuestoDetalleView.as_view(),
        name='presupuesto_detalle',
    ),
    path(
        'presupuestos/<int:presupuesto_id>/pagos/',
        views.pago_registrar,
        name='pago_registrar',
    ),
    path(
        'presupuestos/<int:presupuesto_id>/transferencias/',
        views.transferencia_enviar,
        name='transferencia_enviar',
    ),
    path(
        'transferencias/<int:transferencia_id>/aprobar/',
        views.transferencia_aprobar,
        name='transferencia_aprobar',
    ),
    path(
        'transferencias/<int:transferencia_id>/comprobantes/',
        views.transferencia_comprobantes_agregar,
        name='transferencia_comprobantes_agregar',
    ),
    path(
        'comprobantes/<int:comprobante_id>/reemplazar/',
        views.comprobante_reemplazar,
        name='comprobante_reemplazar',
    ),
    path(
        'transferencias/<int:transferencia_id>/rechazar/',
        views.transferencia_rechazar,
        name='transferencia_rechazar',
    ),
    path(
        'presupuestos/<int:presupuesto_id>/reembolsos/',
        views.reembolso_registrar,
        name='reembolso_registrar',
    ),
    path(
        'presupuestos/<int:presupuesto_id>/reembolsos-renta/',
        views.reembolso_renta_registrar,
        name='reembolso_renta_registrar',
    ),
]

from io import BytesIO

from django.core import signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.alquileres.models import SolicitudAlquiler
from apps.cuentas.models import RolUsuario, UsuarioPersonalizado
from apps.inventario.models import Categoria, Maquinaria, Unidad
from .models import (
    ComprobanteTransferencia,
    CuentaBancariaEmpresa,
    PagoAlquiler,
    PresupuestoAlquiler,
    TransferenciaPago,
)
from .views import datos_revision


class TransferenciaBancariaTests(TestCase):
    def setUp(self):
        """Prepara los datos necesarios para cada prueba."""
        self.admin = UsuarioPersonalizado.objects.create_user(
            email='admin-transferencia@example.com',
            password='pass',
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.cliente = UsuarioPersonalizado.objects.create_user(
            email='cliente-transferencia@example.com',
            password='pass',
            rol=RolUsuario.CLIENTE,
        )
        categoria = Categoria.objects.create(nombre='Transferencias')
        maquinaria = Maquinaria.objects.create(
            categoria=categoria,
            codigo='TRF-01',
            nombre='Excavadora bancaria',
            costo_adquisicion=1000,
            tarifa_diaria=1000,
            tarifa_semanal=5000,
            tarifa_mensual=15000,
            deposito_garantia=500,
        )
        self.unidad = Unidad.objects.create(
            maquinaria=maquinaria,
            numero_serie='TRF-SERIE',
        )
        self.solicitud = SolicitudAlquiler.objects.create(
            cliente=self.cliente,
            unidad=self.unidad,
            estado='Aprobada',
            fecha_inicio=timezone.localdate(),
            fecha_fin=timezone.localdate(),
            fecha_revision=timezone.now(),
            revisado_por=self.admin,
        )
        self.presupuesto = PresupuestoAlquiler.objects.create(
            solicitud=self.solicitud,
            tarifa_periodo=1000,
            importe_renta=1000,
            deposito_garantia=500,
        )
        CuentaBancariaEmpresa.objects.create(
            banco='Banco de prueba',
            titular='MaquiRent',
            tipo_cuenta='Ahorros',
            numero_cuenta='123456789',
        )

    def comprobante(self, nombre='comprobante.png'):
        """Crea un archivo de comprobante para la prueba."""
        salida = BytesIO()
        Image.new('RGB', (20, 20), color='white').save(salida, format='PNG')
        return SimpleUploadedFile(
            nombre,
            salida.getvalue(),
            content_type='image/png',
        )

    def enviar_transferencia(self):
        """Envía una transferencia de prueba con sus comprobantes."""
        self.client.force_login(self.cliente)
        return self.client.post(
            reverse(
                'ventas:transferencia_enviar',
                args=[self.presupuesto.pk],
            ),
            {
                'concepto': 'total',
                'referencia': 'TRF-001',
                'comprobantes': [
                    self.comprobante('uno.png'),
                    self.comprobante('dos.png'),
                ],
            },
            follow=True,
        )

    def test_transferencia_solo_se_habilita_despues_de_aprobar(self):
        """Comprueba que la transferencia se habilita al aprobar la solicitud."""
        self.solicitud.estado = 'Pendiente'
        self.solicitud.save(update_fields=['estado'])
        self.client.force_login(self.cliente)

        detalle = self.client.get(
            reverse('ventas:presupuesto_detalle', args=[self.presupuesto.pk])
        )
        self.assertNotContains(detalle, 'Pagar por transferencia bancaria')
        envio = self.client.post(
            reverse('ventas:transferencia_enviar', args=[self.presupuesto.pk]),
            {},
        )
        self.assertRedirects(
            envio,
            reverse('ventas:presupuesto_detalle', args=[self.presupuesto.pk]),
        )
        self.assertFalse(TransferenciaPago.objects.exists())

    def test_cliente_envia_varios_comprobantes_sin_registrar_pago_antes(self):
        """Comprueba el envío de varios comprobantes sin registrar pagos anticipados."""
        respuesta = self.enviar_transferencia()

        transferencia = TransferenciaPago.objects.get()
        self.assertEqual(transferencia.estado, 'pendiente')
        self.assertEqual(transferencia.concepto, 'total')
        self.assertEqual(transferencia.monto, 1500)
        self.assertEqual(transferencia.monto_renta, 1000)
        self.assertEqual(transferencia.monto_deposito, 500)
        self.assertEqual(transferencia.comprobantes.count(), 2)
        self.assertFalse(PagoAlquiler.objects.exists())
        self.assertContains(
            respuesta,
            'En un plazo de 24 horas el administrador confirmará el pago realizado',
        )
        self.assertEqual(self.solicitud.presupuesto.transferencias.get(), transferencia)
        self.client.force_login(self.admin)
        detalle_solicitud = self.client.get(
            reverse(
                'alquileres:solicitud_detalle',
                args=[self.solicitud.pk],
            )
        )
        self.assertContains(detalle_solicitud, 'Comprobantes de transferencia')
        self.assertContains(
            detalle_solicitud,
            'Comprobante de transferencia 1',
        )

    def test_cliente_agrega_comprobantes_mientras_transferencia_esta_pendiente(self):
        """Comprueba que el cliente puede añadir comprobantes a una transferencia pendiente."""
        self.enviar_transferencia()
        transferencia = TransferenciaPago.objects.get()
        self.client.force_login(self.cliente)

        respuesta = self.client.post(
            reverse(
                'ventas:transferencia_comprobantes_agregar',
                args=[transferencia.pk],
            ),
            {'comprobantes': self.comprobante('tres.png')},
            follow=True,
        )

        self.assertContains(
            respuesta,
            'Los comprobantes adicionales se agregaron correctamente.',
        )
        self.assertEqual(transferencia.comprobantes.count(), 3)
        self.assertEqual(TransferenciaPago.objects.count(), 1)

    def test_cliente_reemplaza_comprobante_rechazado_sin_crear_otro(self):
        """Comprueba que el cliente reemplaza un comprobante rechazado sin duplicarlo."""
        self.enviar_transferencia()
        transferencia = TransferenciaPago.objects.get()
        comprobante = transferencia.comprobantes.first()
        ruta_anterior = comprobante.imagen.name
        self.client.force_login(self.admin)
        self.client.post(
            reverse('ventas:transferencia_rechazar', args=[transferencia.pk]),
            {'observacion': 'Comprobante borroso.'},
        )
        self.client.force_login(self.cliente)

        respuesta = self.client.post(
            reverse('ventas:comprobante_reemplazar', args=[comprobante.pk]),
            {'imagen': self.comprobante('corregido.png')},
            follow=True,
        )

        transferencia.refresh_from_db()
        comprobante.refresh_from_db()
        self.assertContains(respuesta, 'se reemplazó correctamente')
        self.assertEqual(transferencia.estado, 'pendiente')
        self.assertEqual(transferencia.observacion, '')
        self.assertNotEqual(comprobante.imagen.name, ruta_anterior)
        self.assertEqual(transferencia.comprobantes.count(), 2)
        self.assertFalse(
            ComprobanteTransferencia.objects.filter(
                imagen=ruta_anterior
            ).exists()
        )

    def test_pago_parcial_detecta_el_deposito_pendiente(self):
        """Comprueba que se detecta el depósito pendiente tras un pago parcial."""
        PagoAlquiler.objects.create(
            presupuesto=self.presupuesto,
            concepto='renta',
            monto=1000,
            metodo='transferencia',
            referencia='RENTA-001',
            registrado_por=self.admin,
        )
        self.client.force_login(self.cliente)
        detalle = self.client.get(
            reverse('ventas:presupuesto_detalle', args=[self.presupuesto.pk])
        )
        self.assertContains(detalle, 'Falta únicamente el')
        self.assertContains(detalle, 'depósito')
        self.assertContains(detalle, 'RD$500')

    def test_cliente_envia_renta_y_deposito_separados_para_una_sola_revision(self):
        """Comprueba el envío de renta y depósito separados para una sola revisión."""
        self.client.force_login(self.cliente)
        respuesta = self.client.post(
            reverse('ventas:transferencia_enviar', args=[self.presupuesto.pk]),
            {
                'concepto': 'renta',
                'referencia': 'DOS-TRANSFERENCIAS',
                'comprobantes': self.comprobante('renta.png'),
                'comprobantes_adicionales': self.comprobante('deposito.png'),
            },
            follow=True,
        )

        transferencia = TransferenciaPago.objects.get()
        self.assertContains(respuesta, 'Transferencia enviada.')
        self.assertEqual(transferencia.concepto, 'total')
        self.assertEqual(transferencia.monto_renta, 1000)
        self.assertEqual(transferencia.monto_deposito, 500)
        self.assertEqual(transferencia.comprobantes.count(), 2)
        self.assertEqual(
            list(
                transferencia.comprobantes.order_by('concepto').values_list(
                    'concepto', flat=True
                )
            ),
            ['deposito', 'renta'],
        )

    def test_pago_separado_exige_comprobante_del_concepto_restante(self):
        """Comprueba que los pagos separados exigen el comprobante del concepto restante."""
        self.client.force_login(self.cliente)

        respuesta = self.client.post(
            reverse('ventas:transferencia_enviar', args=[self.presupuesto.pk]),
            {
                'concepto': 'renta',
                'comprobantes': self.comprobante('renta.png'),
            },
        )

        self.assertContains(
            respuesta,
            'Agrega el comprobante correspondiente al depósito',
        )
        self.assertFalse(TransferenciaPago.objects.exists())

    def test_admin_rechaza_y_cliente_puede_volver_a_enviar(self):
        """Comprueba el rechazo administrativo y el reenvío por parte del cliente."""
        self.enviar_transferencia()
        transferencia = TransferenciaPago.objects.get()
        self.client.force_login(self.admin)

        respuesta = self.client.post(
            reverse('ventas:transferencia_rechazar', args=[transferencia.pk]),
            {'observacion': 'El comprobante está borroso.'},
            follow=True,
        )

        transferencia.refresh_from_db()
        self.assertEqual(transferencia.estado, 'rechazada')
        self.assertContains(respuesta, 'El comprobante está borroso.')
        self.assertContains(
            respuesta,
            'La transferencia fue observada.',
        )
        segunda = self.enviar_transferencia()
        self.assertContains(
            segunda,
            'Transferencia enviada.',
        )
        self.assertEqual(
            TransferenciaPago.objects.filter(
                presupuesto=self.presupuesto,
                estado='pendiente',
            ).count(),
            1,
        )

    def test_admin_aprueba_registra_pago_y_confirma_reserva(self):
        """Comprueba la aprobación, registro del pago y confirmación de la reserva."""
        self.enviar_transferencia()
        transferencia = TransferenciaPago.objects.get()
        self.client.force_login(self.admin)
        revision = signing.dumps(
            datos_revision(self.solicitud, []),
            salt='confirmar-reserva',
        )

        respuesta = self.client.post(
            reverse('ventas:transferencia_aprobar', args=[transferencia.pk]),
            {'revision_reserva': revision},
        )

        self.assertRedirects(
            respuesta,
            reverse('ventas:presupuesto_detalle', args=[self.presupuesto.pk]),
        )
        transferencia.refresh_from_db()
        self.solicitud.refresh_from_db()
        self.unidad.refresh_from_db()
        pagos = list(PagoAlquiler.objects.order_by('concepto'))
        self.assertEqual(transferencia.estado, 'aprobada')
        self.assertEqual(len(pagos), 2)
        pago_deposito, pago_renta = pagos
        self.assertEqual(pago_deposito.concepto, 'deposito')
        self.assertEqual(pago_deposito.metodo, 'transferencia')
        self.assertEqual(pago_deposito.monto, 500)
        self.assertEqual(pago_renta.concepto, 'renta')
        self.assertEqual(pago_renta.metodo, 'transferencia')
        self.assertEqual(pago_renta.monto, 1000)
        self.assertEqual(transferencia.pago, pago_renta)
        self.assertEqual(transferencia.pago_deposito, pago_deposito)
        self.assertIsNotNone(self.solicitud.fecha_confirmacion)
        self.assertEqual(self.unidad.estado, 'Alquilado')

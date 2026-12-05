from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.alquileres.models import SolicitudAlquiler
from apps.cuentas.models import RolUsuario, UsuarioPersonalizado
from apps.inventario.models import Categoria, Maquinaria, Unidad


class EstadoClienteTests(TestCase):
    def setUp(self):
        """Crea un administrador y un cliente para las pruebas."""
        self.administrador = UsuarioPersonalizado.objects.create_user(
            email='admin-clientes@example.com',
            password='test-password',
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.cliente = UsuarioPersonalizado.objects.create_user(
            email='cliente-estado@example.com',
            password='test-password',
            rol=RolUsuario.CLIENTE,
        )

    def cambiar_estado(self, **datos):
        """Env?a la acci?n de cambio de estado para el cliente de prueba."""
        return self.client.post(
            reverse('clientes:cliente_cambiar_estado', args=[self.cliente.pk]),
            datos,
        )

    def test_administrador_inactiva_y_reactiva_cliente_manualmente(self):
        """Comprueba la inactivaci?n con motivo y la reactivaci?n por un administrador."""
        self.client.force_login(self.administrador)

        respuesta = self.cambiar_estado(
            accion='inactivar',
            motivo='Solicitud personal del cliente.',
        )

        self.assertRedirects(
            respuesta,
            reverse('clientes:cliente_detalle', args=[self.cliente.pk]),
        )
        self.cliente.refresh_from_db()
        self.assertFalse(self.cliente.is_active)
        self.assertEqual(
            self.cliente.motivo_inactivacion,
            'Solicitud personal del cliente.',
        )

        self.cambiar_estado(accion='activar')
        self.cliente.refresh_from_db()
        self.assertTrue(self.cliente.is_active)
        self.assertEqual(self.cliente.motivo_inactivacion, '')

    def test_inactivacion_exige_motivo(self):
        """Comprueba que no se inactive al cliente sin motivo."""
        self.client.force_login(self.administrador)

        self.cambiar_estado(accion='inactivar', motivo=' ')

        self.cliente.refresh_from_db()
        self.assertTrue(self.cliente.is_active)

    def test_cliente_no_puede_cambiar_su_propio_estado(self):
        """Comprueba que un cliente no pueda modificar su estado."""
        self.client.force_login(self.cliente)

        respuesta = self.cambiar_estado(
            accion='inactivar',
            motivo='Intento no autorizado.',
        )

        self.assertEqual(respuesta.status_code, 403)
        self.cliente.refresh_from_db()
        self.assertTrue(self.cliente.is_active)

    def test_historial_muestra_los_mismos_estados_que_alquileres(self):
        """Comprueba que el historial coincida con los estados visibles de alquiler."""
        categoria = Categoria.objects.create(nombre='Historial de clientes')
        maquinaria = Maquinaria.objects.create(
            categoria=categoria,
            codigo='HIS-01',
            nombre='Excavadora de historial',
            costo_adquisicion=1000,
            tarifa_diaria=100,
            tarifa_semanal=500,
            tarifa_mensual=1500,
            deposito_garantia=100,
        )
        unidad = Unidad.objects.create(
            maquinaria=maquinaria,
            numero_serie='HIS-SERIE-01',
        )
        fecha = timezone.localdate()
        estados = (
            ({'estado': 'Pendiente'}, 'Pendiente de aprobación'),
            ({'estado': 'Rechazada'}, 'Rechazado'),
            ({'estado': 'Vencida'}, 'Vencido'),
            ({'estado': 'Cancelada'}, 'Cancelada'),
            (
                {
                    'estado': 'Aprobada',
                    'fecha_salida': timezone.now(),
                    'entregado_por': self.administrador,
                },
                'En uso',
            ),
            (
                {
                    'estado': 'Aprobada',
                    'fecha_salida': timezone.now() - timedelta(minutes=1),
                    'entregado_por': self.administrador,
                    'fecha_retorno': timezone.now(),
                    'recibido_por': self.administrador,
                },
                'Devuelto',
            ),
        )
        solicitudes = []
        for indice, (campos, _) in enumerate(estados):
            solicitudes.append(
                SolicitudAlquiler.objects.create(
                    cliente=self.cliente,
                    unidad=unidad,
                    fecha_inicio=fecha + timedelta(days=indice * 5),
                    fecha_fin=fecha + timedelta(days=indice * 5 + 1),
                    **campos,
                )
            )

        self.client.force_login(self.administrador)
        respuesta = self.client.get(
            reverse('clientes:cliente_detalle', args=[self.cliente.pk])
        )

        self.assertEqual(respuesta.status_code, 200)
        for solicitud, (_, esperado) in zip(solicitudes, estados):
            with self.subTest(esperado=esperado):
                self.assertContains(
                    respuesta,
                    solicitud.estado_cliente,
                    count=1,
                )
                self.assertEqual(solicitud.estado_cliente, esperado)

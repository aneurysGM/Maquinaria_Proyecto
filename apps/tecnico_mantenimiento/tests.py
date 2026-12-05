from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.cuentas.models import RolUsuario, UsuarioPersonalizado
from apps.inventario.models import Categoria, Maquinaria, Unidad
from apps.mantenimiento.models import Mantenimiento


class GestionTecnicosTests(TestCase):
    def setUp(self):
        """Prepara cuentas para probar la gestión y permisos de técnicos."""
        self.admin = UsuarioPersonalizado.objects.create_user(
            email='admin-gestion@example.com', password='pass', rol=RolUsuario.ADMINISTRADOR,
        )
        self.tecnico = UsuarioPersonalizado.objects.create_user(
            email='tecnico-gestion@example.com', password='pass', rol=RolUsuario.TECNICO,
        )
        self.client.force_login(self.admin)

    def test_activar_inactivar_eliminar_y_permisos(self):
        """Comprueba la activación, inactivación y eliminación con sus permisos."""
        estado = reverse('tecnico_mantenimiento:cambiar_estado', args=[self.tecnico.pk])
        eliminar = reverse('tecnico_mantenimiento:eliminar', args=[self.tecnico.pk])
        self.assertEqual(self.client.get(estado).status_code, 405)
        self.client.post(estado)
        self.tecnico.refresh_from_db()
        self.assertFalse(self.tecnico.is_active)
        self.client.post(estado)
        self.tecnico.refresh_from_db()
        self.assertTrue(self.tecnico.is_active)
        self.client.force_login(self.tecnico)
        self.assertEqual(self.client.post(eliminar).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post(eliminar)
        self.assertFalse(UsuarioPersonalizado.objects.filter(pk=self.tecnico.pk).exists())

    def test_historial_protegido_y_orden_abierta(self):
        """Comprueba las restricciones por historial y órdenes abiertas."""
        categoria = Categoria.objects.create(nombre='Taller')
        maquinaria = Maquinaria.objects.create(
            categoria=categoria, codigo='TEC-01', nombre='Equipo',
            costo_adquisicion=1000, tarifa_diaria=100,
            tarifa_semanal=500, tarifa_mensual=1500,
        )
        unidad = Unidad.objects.create(maquinaria=maquinaria, numero_serie='TEC-01')
        orden = Mantenimiento.objects.create(
            unidad=unidad, fecha=timezone.localdate(), tipo='Correctivo',
            descripcion='Prueba', costo=0, tecnico=self.tecnico,
        )
        estado = reverse('tecnico_mantenimiento:cambiar_estado', args=[self.tecnico.pk])
        self.client.post(estado)
        self.tecnico.refresh_from_db()
        self.assertTrue(self.tecnico.is_active)
        self.client.post(reverse('tecnico_mantenimiento:eliminar', args=[self.tecnico.pk]))
        self.assertTrue(UsuarioPersonalizado.objects.filter(pk=self.tecnico.pk).exists())
        orden.estado = 'finalizada'
        orden.fecha_fin = timezone.localdate()
        orden.save(update_fields=['estado', 'fecha_fin'])
        self.client.post(estado)
        self.tecnico.refresh_from_db()
        self.assertFalse(self.tecnico.is_active)

    def test_confirmacion_de_cuenta_tecnica(self):
        """Comprueba la confirmación de eliminación de una cuenta técnica."""
        url = reverse('tecnico_mantenimiento:eliminar', args=[self.tecnico.pk])
        lista = self.client.get(reverse('tecnico_mantenimiento:lista'))
        self.assertContains(lista, f'href="{url}"')
        self.assertNotContains(lista, 'confirm(')
        respuesta = self.client.get(url)
        self.assertContains(respuesta, self.tecnico.email)
        self.assertContains(respuesta, 'Esta acción no se puede deshacer')
        self.assertContains(respuesta, 'Confirmar eliminación')
        self.assertContains(respuesta, reverse('tecnico_mantenimiento:lista'))
        self.assertTrue(UsuarioPersonalizado.objects.filter(pk=self.tecnico.pk).exists())
        self.client.force_login(self.tecnico)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_confirmacion_de_cuenta_administrativa_bloqueada(self):
        """Comprueba que la confirmación bloquea las cuentas administrativas."""
        self.tecnico.is_staff = True
        self.tecnico.save(update_fields=['is_staff'])
        respuesta = self.client.get(reverse('tecnico_mantenimiento:eliminar', args=[self.tecnico.pk]))
        self.assertContains(respuesta, 'privilegios administrativos')
        self.assertNotContains(respuesta, 'Confirmar eliminación')

    def test_reportes_solo_estan_disponibles_para_administradores(self):
        """Comprueba que los reportes están restringidos a administradores."""
        indice_reportes = reverse('reportes:indice')
        reporte = reverse('reportes:reporte', args=['mantenimientos'])

        self.assertEqual(self.client.get(indice_reportes).status_code, 200)
        self.assertEqual(self.client.get(reporte).status_code, 200)

        self.client.force_login(self.tecnico)
        dashboard = self.client.get(reverse('tecnico_mantenimiento:dashboard'))

        self.assertNotContains(dashboard, f'href="{indice_reportes}"')
        self.assertEqual(self.client.get(indice_reportes).status_code, 403)
        self.assertEqual(self.client.get(reporte).status_code, 403)

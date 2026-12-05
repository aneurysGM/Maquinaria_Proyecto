from datetime import timedelta
import re
import smtplib
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import CodigoRecuperacion, RolUsuario, UsuarioPersonalizado


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
)
class RecuperacionContrasenaTests(TestCase):
    def setUp(self):
        """Crea usuarios de cada rol y prepara las rutas de recuperaci?n."""
        self.usuarios = [
            UsuarioPersonalizado.objects.create_user(
                email=f'usuario-{indice}-recuperacion@example.com',
                password='ClaveAnterior123!',
                rol=rol,
                first_name='Usuario',
            )
            for indice, rol in enumerate((
                RolUsuario.ADMINISTRADOR,
                RolUsuario.CLIENTE,
                RolUsuario.TECNICO,
                RolUsuario.TERCERO,
            ))
        ]
        self.solicitar_url = reverse('cuentas:recuperar_contrasena')
        self.verificar_url = reverse('cuentas:verificar_recuperacion')
        self.nueva_url = reverse('cuentas:nueva_contrasena')

    def solicitar_codigo(self, usuario):
        """Solicita un c?digo y devuelve el registro y el c?digo recibido por correo."""
        respuesta = self.client.post(self.solicitar_url, {'email': usuario.email})
        self.assertRedirects(
            respuesta,
            self.verificar_url,
            fetch_redirect_response=False,
        )
        recuperacion = CodigoRecuperacion.objects.get(usuario=usuario)
        codigo = re.search(r'(\d{6})', mail.outbox[-1].body).group(1)
        return recuperacion, codigo

    def test_flujo_funciona_para_cualquier_rol_y_codigo_es_de_un_solo_uso(self):
        """Comprueba la recuperaci?n para cada rol y el uso ?nico del c?digo."""
        for usuario in self.usuarios:
            with self.subTest(rol=usuario.rol):
                mail.outbox.clear()
                self.client = self.client_class()
                recuperacion, codigo = self.solicitar_codigo(usuario)

                self.assertNotEqual(recuperacion.codigo_hash, codigo)
                self.assertTrue(recuperacion.vigente)
                self.assertEqual(mail.outbox[0].to, [usuario.email])

                respuesta = self.client.post(self.verificar_url, {'codigo': codigo})
                self.assertRedirects(respuesta, self.nueva_url)
                respuesta = self.client.post(self.nueva_url, {
                    'new_password1': 'ClaveNuevaSegura456!',
                    'new_password2': 'ClaveNuevaSegura456!',
                })
                self.assertRedirects(respuesta, reverse('cuentas:login'))

                usuario.refresh_from_db()
                recuperacion.refresh_from_db()
                self.assertTrue(usuario.check_password('ClaveNuevaSegura456!'))
                self.assertFalse(recuperacion.vigente)
                self.assertIsNotNone(recuperacion.usado_en)
                self.assertRedirects(
                    self.client.get(self.nueva_url),
                    self.solicitar_url,
                    fetch_redirect_response=False,
                )

    def test_correo_desconocido_no_revela_si_la_cuenta_existe(self):
        """Comprueba que un correo desconocido no revele la existencia de cuentas."""
        respuesta = self.client.post(
            self.solicitar_url,
            {'email': 'no-registrado@example.com'},
        )

        self.assertRedirects(
            respuesta,
            self.verificar_url,
            fetch_redirect_response=False,
        )
        self.assertEqual(len(mail.outbox), 0)
        self.assertContains(
            self.client.get(self.verificar_url),
            'Verifica tu correo',
        )
        self.assertEqual(
            self.client.post(self.verificar_url, {'codigo': '123456'}).status_code,
            400,
        )

    def test_codigo_incorrecto_agota_los_intentos(self):
        """Comprueba que los intentos incorrectos invaliden el c?digo."""
        _, _ = self.solicitar_codigo(self.usuarios[1])

        for numero in range(CodigoRecuperacion.MAXIMO_INTENTOS):
            respuesta = self.client.post(
                self.verificar_url,
                {'codigo': f'{999998 - numero:06d}'},
            )

        recuperacion = CodigoRecuperacion.objects.get(usuario=self.usuarios[1])
        self.assertEqual(recuperacion.intentos, CodigoRecuperacion.MAXIMO_INTENTOS)
        self.assertFalse(recuperacion.vigente)
        self.assertEqual(respuesta.status_code, 400)

    def test_codigo_expirado_no_permite_cambiar_contrasena(self):
        """Comprueba que un c?digo vencido no habilite el cambio de contrase?a."""
        recuperacion, codigo = self.solicitar_codigo(self.usuarios[1])
        recuperacion.expira_en = timezone.now() - timedelta(seconds=1)
        recuperacion.save(update_fields=['expira_en'])

        respuesta = self.client.post(self.verificar_url, {'codigo': codigo})

        self.assertEqual(respuesta.status_code, 400)
        self.assertNotIn('recuperacion_contrasena_verificado', self.client.session)

    def test_enlace_de_recuperacion_aparece_en_login(self):
        """Comprueba que el inicio de sesi?n incluya el enlace de recuperaci?n."""
        self.assertContains(
            self.client.get(reverse('cuentas:login')),
            reverse('cuentas:recuperar_contrasena'),
        )

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST_PASSWORD='',
    )
    def test_smtp_sin_configurar_informa_el_error_sin_revelar_la_cuenta(self):
        """Comprueba el aviso de SMTP sin configurar para correos conocidos y desconocidos."""
        for correo in (self.usuarios[0].email, 'no-registrado@example.com'):
            with self.subTest(correo=correo):
                respuesta = self.client.post(self.solicitar_url, {'email': correo})
                self.assertContains(
                    respuesta,
                    'El servicio de correo no está configurado',
                    status_code=503,
                )
        self.assertFalse(CodigoRecuperacion.objects.exists())

    def test_error_smtp_invalida_el_codigo_y_muestra_aviso_generico(self):
        """Comprueba que un fallo de env?o invalide el c?digo y muestre un aviso gen?rico."""
        with patch(
            'apps.cuentas.correos.send_mail',
            side_effect=smtplib.SMTPException('error de prueba'),
        ), self.assertLogs('apps.cuentas.correos', level='ERROR'):
            respuesta = self.client.post(
                self.solicitar_url, {'email': self.usuarios[0].email},
                follow=True,
            )

        self.assertContains(respuesta, 'Si no recibes el código')
        self.assertFalse(CodigoRecuperacion.objects.get(usuario=self.usuarios[0]).vigente)
        self.assertEqual(self.client.session['recuperacion_contrasena_id'], 0)

    def test_aviso_generico_tambien_aparece_para_correo_desconocido(self):
        """Comprueba el aviso gen?rico para un correo no registrado."""
        respuesta = self.client.post(
            self.solicitar_url,
            {'email': 'no-registrado@example.com'},
            follow=True,
        )
        self.assertContains(respuesta, 'Si no recibes el código')

    def test_solicitud_repetida_conserva_el_codigo_anterior(self):
        """Comprueba que una solicitud inmediata reutilice el c?digo anterior."""
        usuario = self.usuarios[2]
        recuperacion, codigo = self.solicitar_codigo(usuario)

        respuesta = self.client.post(self.solicitar_url, {'email': usuario.email.upper()})

        self.assertRedirects(respuesta, self.verificar_url, fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self.client.session['recuperacion_contrasena_id'], recuperacion.pk)
        self.assertRedirects(
            self.client.post(self.verificar_url, {'codigo': codigo}),
            self.nueva_url,
        )

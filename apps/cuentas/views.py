import logging
import secrets
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.views import LoginView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse_lazy
from django.db.models import Q
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.generic import CreateView,TemplateView
from apps.alquileres.models import SolicitudAlquiler
from apps.alquileres.reservas import reservas_confirmadas
from apps.cierre_mensual.consultas import ingresos_periodo_actual
from apps.inventario.models import Unidad
from apps.mantenimiento.consultas import mantenimientos_abiertos
from apps.ventas.consultas import presupuestos_con_pago_vencido
from .correos import configuracion_correo_disponible, enviar_correo
from .forms import (
    CorreoAuthenticationForm,
    NuevaContrasenaRecuperacionForm,
    RecuperarContrasenaForm,
    RegistroClienteForm,
    VerificarCodigoRecuperacionForm,
)
from .models import CodigoRecuperacion, UsuarioPersonalizado

logger = logging.getLogger(__name__)

class IniciarSesionView(LoginView):
    """
    Vista de inicio de sesión personalizada. 
    Como configuramos USERNAME_FIELD = 'email', Django autenticará automáticamente 
    usando el correo electrónico.
    """
    template_name = 'cuentas/login.html'
    authentication_form = CorreoAuthenticationForm
    redirect_authenticated_user = True

    def get_success_url(self):
        """Obliga a cambiar la contrase?a en el primer inicio o usa el destino solicitado."""
        if self.request.user.is_authenticated and self.request.user.primer_inicio_sesion:
            return reverse_lazy('configuraciones:cambiar_contrasena')
        return self.get_redirect_url() or reverse_lazy('cuentas:dashboard')


class RegistrarClienteView(CreateView):
    """
    Vista encargada del registro público de nuevos clientes.
    """
    form_class = RegistroClienteForm
    template_name = 'cuentas/registro.html'
    success_url = reverse_lazy('cuentas:login')

    def get_context_data(self, **kwargs):
        """Indica a la plantilla si el registro corresponde al primer usuario."""
        context = super().get_context_data(**kwargs)
        # Evaluamos si la tabla de usuarios está completamente vacía
        context['es_primer_usuario'] = not UsuarioPersonalizado.objects.exists()
        return context


RESET_ID_SESSION_KEY = 'recuperacion_contrasena_id'
RESET_VERIFICADO_SESSION_KEY = 'recuperacion_contrasena_verificado'


@method_decorator(never_cache, name='dispatch')
class SolicitarRecuperacionView(View):
    template_name = 'cuentas/recuperar_contrasena.html'

    def get(self, request):
        """Muestra la solicitud de recuperaci?n o redirige al usuario autenticado."""
        if request.user.is_authenticated:
            return redirect('cuentas:dashboard')
        return render(request, self.template_name, {'form': RecuperarContrasenaForm()})

    @method_decorator(sensitive_post_parameters('email'))
    def post(self, request):
        """Solicita un c?digo de recuperaci?n sin revelar si el correo pertenece a una cuenta."""
        form = RecuperarContrasenaForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {'form': form})

        if not configuracion_correo_disponible():
            logger.error('La recuperación de contraseña no está disponible: falta configurar el correo.')
            request.session.pop(RESET_ID_SESSION_KEY, None)
            request.session.pop(RESET_VERIFICADO_SESSION_KEY, None)
            form.add_error(
                None,
                'El servicio de correo no está configurado. Contacta al administrador.',
            )
            return render(request, self.template_name, {'form': form}, status=503)

        correo = form.cleaned_data['email'].lower()
        usuario = UsuarioPersonalizado.objects.filter(
            email__iexact=correo,
            is_active=True,
        ).first()
        recuperacion = None
        codigo = None
        ahora = timezone.now()

        if usuario is not None:
            recuperacion = CodigoRecuperacion.objects.filter(
                usuario=usuario,
                usado_en__isnull=True,
                intentos__lt=CodigoRecuperacion.MAXIMO_INTENTOS,
                creado_en__gt=ahora - timedelta(minutes=1),
            ).first()
            if recuperacion is None:
                codigo = f'{secrets.randbelow(1_000_000):06d}'
                with transaction.atomic():
                    CodigoRecuperacion.objects.filter(
                        usuario=usuario,
                        usado_en__isnull=True,
                    ).update(usado_en=ahora)
                    recuperacion = CodigoRecuperacion.objects.create(
                        usuario=usuario,
                        codigo_hash=make_password(codigo),
                        expira_en=ahora + timedelta(
                            minutes=CodigoRecuperacion.VIDA_MINUTOS,
                        ),
                    )

        if codigo is not None and recuperacion is not None:
            nombre = usuario.get_full_name().strip() or usuario.email
            asunto = 'Código para recuperar tu contraseña en MaquiRent'
            html_contenido = render_to_string(
                'cuentas/emails/recuperar_contrasena.html',
                {
                    'asunto': asunto,
                    'nombre': nombre,
                    'codigo': codigo,
                    'vida_minutos': CodigoRecuperacion.VIDA_MINUTOS,
                },
            )
            enviado = enviar_correo(
                usuario.email,
                asunto,
                (
                    f'Hola {nombre},\n\n'
                    f'Tu código de verificación es: {codigo}\n\n'
                    f'Este código vence en {CodigoRecuperacion.VIDA_MINUTOS} minutos '
                    'y solo puede usarse una vez. Si no solicitaste este cambio, '
                    'ignora este mensaje.\n\n'
                    'Equipo MaquiRent'
                ),
                html_contenido=html_contenido,
            )
            if not enviado:
                CodigoRecuperacion.objects.filter(pk=recuperacion.pk).update(
                    usado_en=timezone.now(),
                )
                recuperacion = None

        request.session[RESET_ID_SESSION_KEY] = (
            recuperacion.pk if recuperacion is not None else 0
        )
        request.session.pop(RESET_VERIFICADO_SESSION_KEY, None)
        messages.info(
            request,
            'Si el correo está registrado, se intentará enviar un código válido por 15 minutos. '
            'Si no recibes el código, revisa spam, espera un minuto antes de solicitar otro '
            'y contacta al administrador si el problema continúa.',
        )
        return redirect('cuentas:verificar_recuperacion')


@method_decorator(never_cache, name='dispatch')
class VerificarRecuperacionView(View):
    template_name = 'cuentas/verificar_recuperacion.html'

    def obtener_recuperacion(self, request):
        """Busca la recuperaci?n de la sesi?n para un usuario activo."""
        recuperacion_id = request.session.get(RESET_ID_SESSION_KEY)
        if recuperacion_id is None:
            return None
        return CodigoRecuperacion.objects.select_related('usuario').filter(
            pk=recuperacion_id,
            usuario__is_active=True,
        ).first()

    def get(self, request):
        """Muestra la verificaci?n si existe una solicitud en la sesi?n."""
        if request.session.get(RESET_ID_SESSION_KEY) is None:
            return redirect('cuentas:recuperar_contrasena')
        return render(request, self.template_name, {
            'form': VerificarCodigoRecuperacionForm(),
        })

    @method_decorator(sensitive_post_parameters('codigo'))
    def post(self, request):
        """Verifica el c?digo vigente y registra los intentos fallidos."""
        form = VerificarCodigoRecuperacionForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {'form': form})

        recuperacion_id = request.session.get(RESET_ID_SESSION_KEY)
        with transaction.atomic():
            recuperacion = CodigoRecuperacion.objects.select_for_update().filter(
                pk=recuperacion_id,
                usuario__is_active=True,
            ).select_related('usuario').first()
            if recuperacion is None or not recuperacion.vigente:
                request.session.pop(RESET_ID_SESSION_KEY, None)
                form.add_error(
                    'codigo',
                    'El código expiró o ya no es válido. Solicita uno nuevo.',
                )
            elif check_password(form.cleaned_data['codigo'], recuperacion.codigo_hash):
                recuperacion.verificado_en = timezone.now()
                recuperacion.save(update_fields=['verificado_en'])
                request.session[RESET_VERIFICADO_SESSION_KEY] = recuperacion.pk
                return redirect('cuentas:nueva_contrasena')
            else:
                recuperacion.intentos += 1
                recuperacion.save(update_fields=['intentos'])
                form.add_error('codigo', 'El código ingresado no es correcto.')

        return render(request, self.template_name, {'form': form}, status=400)


@method_decorator(never_cache, name='dispatch')
class NuevaContrasenaRecuperacionView(View):
    template_name = 'cuentas/nueva_contrasena.html'

    def obtener_recuperacion(self, request):
        """Busca la recuperaci?n verificada de la sesi?n para un usuario activo."""
        recuperacion_id = request.session.get(RESET_VERIFICADO_SESSION_KEY)
        if recuperacion_id is None:
            return None
        return CodigoRecuperacion.objects.select_related('usuario').filter(
            pk=recuperacion_id,
            usuario__is_active=True,
            verificado_en__isnull=False,
        ).first()

    def get(self, request):
        """Muestra el formulario de contrase?a solo si la recuperaci?n sigue vigente."""
        recuperacion = self.obtener_recuperacion(request)
        if recuperacion is None or not recuperacion.vigente:
            request.session.pop(RESET_VERIFICADO_SESSION_KEY, None)
            return redirect('cuentas:recuperar_contrasena')
        return render(request, self.template_name, {
            'form': NuevaContrasenaRecuperacionForm(recuperacion.usuario),
        })

    @method_decorator(sensitive_post_parameters('new_password1', 'new_password2'))
    def post(self, request):
        """Cambia la contrase?a con un c?digo verificado y lo marca como usado."""
        recuperacion_id = request.session.get(RESET_VERIFICADO_SESSION_KEY)
        with transaction.atomic():
            recuperacion = CodigoRecuperacion.objects.select_for_update().filter(
                pk=recuperacion_id,
                usuario__is_active=True,
                verificado_en__isnull=False,
            ).select_related('usuario').first()
            if recuperacion is None or not recuperacion.vigente:
                request.session.pop(RESET_VERIFICADO_SESSION_KEY, None)
                return redirect('cuentas:recuperar_contrasena')

            form = NuevaContrasenaRecuperacionForm(
                recuperacion.usuario,
                request.POST,
            )
            if not form.is_valid():
                return render(request, self.template_name, {'form': form}, status=400)

            usuario = form.save()
            if usuario.primer_inicio_sesion:
                usuario.primer_inicio_sesion = False
                usuario.save(update_fields=['primer_inicio_sesion'])
            recuperacion.usado_en = timezone.now()
            recuperacion.save(update_fields=['usado_en'])

        request.session.pop(RESET_ID_SESSION_KEY, None)
        request.session.pop(RESET_VERIFICADO_SESSION_KEY, None)
        messages.success(request, 'Tu contraseña se actualizó correctamente. Ya puedes iniciar sesión.')
        return redirect('cuentas:login')

class DashboardAdminView(LoginRequiredMixin, TemplateView):
    template_name = 'dashboard/admin_index.html'
    login_url = 'cuentas:login'

    def get_template_names(self):
        """Selecciona el panel de cliente cuando corresponde."""
        if self.request.user.es_cliente and not self.request.user.es_administrador:
            return ['dashboard/cliente_index.html']
        return super().get_template_names()

    def get(self, request, *args, **kwargs):
        """Redirige a los t?cnicos a su panel de mantenimiento."""
        if request.user.es_tecnico and not request.user.es_administrador:
            return redirect('tecnico_mantenimiento:dashboard')
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Prepara los datos de maquinaria, solicitudes e indicadores seg?n el rol."""
        context = super().get_context_data(**kwargs)
        usuario = self.request.user
        unidades = Unidad.objects.select_related(
            'maquinaria__categoria', 'maquinaria__marca',
            'maquinaria__registrada_por',
        ).prefetch_related('maquinaria__imagenes').filter(
            activo=True,
            estado='Disponible',
            maquinaria__activo=True,
        )
        if usuario.es_cliente and not usuario.es_administrador:
            from apps.alquileres.views import solicitudes_consultables
            context['solicitudes'] = [s for s in solicitudes_consultables(usuario)
                                      if s.estado_cliente not in ('Rechazado', 'Vencido', 'Devuelto')]
            context['maquinarias_disponibles'] = unidades
            return context

        if usuario.es_administrador:
            unidades = unidades.filter(
                Q(maquinaria__registrada_por=usuario)
                | Q(maquinaria__registrada_por__isnull=True)
            )
            ahora = timezone.now()
            local = timezone.localtime(ahora, timezone.get_default_timezone())
            pendientes = SolicitudAlquiler.objects.filter(estado='Pendiente').select_related(
                'cliente', 'unidad__maquinaria__marca',
            ).order_by('fecha_creacion', 'pk')
            mantenimientos = mantenimientos_abiertos()
            pagos_vencidos = presupuestos_con_pago_vencido(ahora=ahora)
            context['kpis'] = {
                'disponibles': unidades.count(),
                'solicitudes_pendientes': pendientes.count(),
                'alquileres_activos': reservas_confirmadas().count(),
                'en_mantenimiento': Unidad.objects.filter(estado='Mantenimiento').count(),
                'ingresos_mes': ingresos_periodo_actual(),
            }
            context.update({
                'solicitudes_pendientes': pendientes[:5],
                'mantenimientos_atencion': mantenimientos[:5],
                'mantenimientos_atencion_total': mantenimientos.count(),
                'pagos_vencidos': pagos_vencidos[:5],
                'pagos_vencidos_total': len(pagos_vencidos),
                'hoy': local.date(),
            })
        elif not usuario.es_cliente:
            unidades = unidades.none()

        context['maquinarias_disponibles'] = unidades
        return context
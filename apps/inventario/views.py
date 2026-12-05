from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.urls import reverse, reverse_lazy
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
    View,
)
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.http import HttpResponseRedirect
from apps.configuraciones.models import DatosSoporte
from .models import Categoria, Maquinaria, Unidad
from .forms import (
    CategoriaForm,
    MaquinariaComentarioForm,
    MaquinariaImagenFormSet,
    MaquinariaIntegralForm,
)


class InicioPublicoView(TemplateView):
    template_name = 'publico/index.html'

    def get_context_data(self, **kwargs):
        """Añade datos de soporte y unidades destacadas a la página pública."""
        context = super().get_context_data(**kwargs)
        context['soporte'] = DatosSoporte.obtener()
        context['maquinarias_destacadas'] = Unidad.objects.select_related(
            'maquinaria__categoria', 'maquinaria__marca',
        ).prefetch_related(
            'maquinaria__imagenes',
        ).filter(
            activo=True,
            estado='Disponible',
            maquinaria__activo=True,
        ).order_by(
            '-maquinaria__fecha_modificacion',
        )[:6]
        return context


class CatalogoPublicoView(ListView):
    model = Unidad
    template_name = 'publico/catalogo.html'
    context_object_name = 'maquinarias'

    def get_queryset(self):
        """Filtra las unidades visibles en el catálogo público."""
        queryset = Unidad.objects.select_related(
            'maquinaria__categoria', 'maquinaria__marca',
        ).prefetch_related(
            'maquinaria__imagenes',
        ).filter(
            activo=True,
            estado='Disponible',
            maquinaria__activo=True,
        )

        query = self.request.GET.get('q', '').strip()
        if query:
            queryset = queryset.filter(
                Q(maquinaria__nombre__icontains=query)
                | Q(maquinaria__codigo__icontains=query)
                | Q(maquinaria__marca__nombre__icontains=query)
                | Q(maquinaria__categoria__nombre__icontains=query)
            )

        categoria_id = self.request.GET.get('categoria', '')
        if categoria_id:
            if categoria_id.isdecimal():
                queryset = queryset.filter(maquinaria__categoria_id=categoria_id)
            else:
                queryset = queryset.none()

        orden = self.request.GET.get('orden', 'recientes')
        ordenes = {
            'recientes': '-maquinaria__fecha_modificacion',
            'precio_bajo': 'maquinaria__tarifa_diaria',
            'precio_alto': '-maquinaria__tarifa_diaria',
        }
        return queryset.order_by(ordenes.get(orden, ordenes['recientes']))

    def get_context_data(self, **kwargs):
        """Añade las categorías para los filtros del catálogo."""
        context = super().get_context_data(**kwargs)
        context['categorias'] = Categoria.objects.all()
        return context


# --- Mixins de permisos para el módulo de Inventario ---
class InventarioConsultaRequiredMixin(UserPassesTestMixin):
    """Permite consultar el inventario solo a cuentas con un rol vigente."""

    def test_func(self):
        """Comprueba si el usuario puede consultar maquinaria."""
        return self.request.user.puede_consultar_maquinaria


class InventarioRegistroRequiredMixin(UserPassesTestMixin):
    """Permite modificar el inventario únicamente al Administrador."""

    def test_func(self):
        """Comprueba si el usuario puede registrar maquinaria."""
        return self.request.user.puede_registrar_maquinaria


class MaquinariaImagenesMixin:
    def get_imagenes_formset(self, form=None):
        """Construye y reutiliza el formulario de imágenes de la maquinaria."""
        if not hasattr(self, '_imagenes_formset'):
            if form is not None:
                maquinaria = form.instance
            elif isinstance(self.object, Unidad):
                maquinaria = self.object.maquinaria
            else:
                maquinaria = self.object

            data = self.request.POST if self.request.method == 'POST' else None
            files = self.request.FILES if self.request.method == 'POST' else None
            self._imagenes_formset = MaquinariaImagenFormSet(
                data=data,
                files=files,
                instance=maquinaria,
            )
        return self._imagenes_formset

    def get_context_data(self, **kwargs):
        """Incluye el formulario de imágenes en el contexto."""
        context = super().get_context_data(**kwargs)
        context['imagenes_formset'] = self.get_imagenes_formset(
            context.get('form')
        )
        return context

    def form_valid(self, form):
        """Valida las imágenes y guarda la maquinaria junto con sus archivos."""
        imagenes_formset = self.get_imagenes_formset(form)
        if not imagenes_formset.is_valid():
            return self.form_invalid(form)

        cantidad_imagenes_del_formset = sum(
            1
            for imagen_form in imagenes_formset.forms
            if imagen_form.cleaned_data
            and not imagen_form.cleaned_data.get('DELETE')
            and imagen_form.cleaned_data.get('imagen')
        )
        cantidad_imagenes_nuevas = bool(
            form.cleaned_data.get('imagen_principal')
        ) + len(form.cleaned_data.get('imagenes_adicionales', []))
        if cantidad_imagenes_del_formset + cantidad_imagenes_nuevas > 8:
            form.add_error(
                'imagenes_adicionales',
                'Puedes cargar un máximo de 8 imágenes en total, incluida la principal.',
            )
            return self.form_invalid(form)

        es_edicion = bool(form.unidad_instancia)
        if not form.instance.pk or form.maquinaria_reactivada:
            form.instance.registrada_por = self.request.user

        try:
            with transaction.atomic():
                self.object = form.save()
                imagenes_formset.instance = self.object
                imagen_principal = form.cleaned_data.get('imagen_principal')
                if imagen_principal:
                    self.object.imagenes.create(
                        imagen=imagen_principal,
                        texto_alternativo=form.cleaned_data.get(
                            'texto_alternativo_principal', ''
                        ),
                    )
                for imagen in form.cleaned_data.get('imagenes_adicionales', []):
                    self.object.imagenes.create(imagen=imagen)
                imagenes_formset.save()
        except ValidationError as error:
            for mensaje in error.messages:
                form.add_error(None, mensaje)
            return self.form_invalid(form)
        except DatabaseError:
            form.add_error(None, 'No se pudo guardar. Actualiza el formulario e inténtalo de nuevo.')
            return self.form_invalid(form)

        if getattr(form, 'maquinaria_reactivada', None):
            mensaje = 'La maquinaria y su unidad se reactivaron correctamente.'
        elif es_edicion:
            mensaje = 'Los datos de la maquinaria se actualizaron correctamente.'
        else:
            mensaje = 'La maquinaria y unidad se guardaron correctamente.'
        messages.success(self.request, mensaje)
        return HttpResponseRedirect(self.get_success_url())

# --- Vistas de Categorías ---
class CategoriaListaView(LoginRequiredMixin, InventarioRegistroRequiredMixin, ListView):
    model = Categoria
    template_name = 'inventario/categoria_lista.html'
    context_object_name = 'categorias'

class CategoriaCrearView(LoginRequiredMixin, InventarioRegistroRequiredMixin, CreateView):
    model = Categoria
    form_class = CategoriaForm
    template_name = 'inventario/categoria_form.html'
    success_url = reverse_lazy('inventario:categoria_lista')


class CategoriaEditarView(LoginRequiredMixin, InventarioRegistroRequiredMixin, UpdateView):
    model = Categoria
    form_class = CategoriaForm
    template_name = 'inventario/categoria_form.html'
    success_url = reverse_lazy('inventario:categoria_lista')

    def form_valid(self, form):
        """Guarda la categoría editada y notifica el resultado."""
        respuesta = super().form_valid(form)
        messages.success(self.request, f'La categoría «{self.object.nombre}» se actualizó correctamente.')
        return respuesta


class CategoriaEliminarView(LoginRequiredMixin, InventarioRegistroRequiredMixin, DeleteView):
    model = Categoria
    template_name = 'inventario/categoria_confirmar_eliminar.html'
    context_object_name = 'categoria'
    success_url = reverse_lazy('inventario:categoria_lista')
    http_method_names = ['get', 'post', 'head', 'options']

    def get_context_data(self, **kwargs):
        """Añade el número de equipos asociados a la confirmación."""
        context = super().get_context_data(**kwargs)
        context['equipos_asociados'] = self.object.maquinarias.count()
        return context

    def form_valid(self, form):
        """Intenta eliminar la categoría y comunica si tiene relaciones protegidas."""
        nombre = self.object.nombre
        try:
            with transaction.atomic():
                self.object.delete()
        except ProtectedError:
            messages.error(
                self.request,
                f'No se puede eliminar la categoría «{nombre}» porque tiene maquinaria asociada. '
                'Reasigna sus equipos a otra categoría antes de eliminarla.',
            )
        else:
            messages.success(self.request, f'La categoría «{nombre}» se eliminó correctamente.')
        return HttpResponseRedirect(self.get_success_url())


# --- Vistas de Maquinaria / Unidad Física ---
class MaquinariaListaView(LoginRequiredMixin, InventarioConsultaRequiredMixin, ListView):
    model = Unidad
    template_name = 'inventario/maquinaria_lista.html' 
    context_object_name = 'unidades'
    
    def get_queryset(self):
        """Obtiene y filtra las unidades del inventario con sus relaciones."""
        # Traemos la unidad junto con los datos de su maquinaria base
        queryset = Unidad.objects.select_related(
            'maquinaria__categoria', 'maquinaria__marca',
        ).prefetch_related(
            'maquinaria__imagenes',
        ).filter(
            activo=True,
            maquinaria__activo=True,
        )
        if self.request.user.es_cliente:
            queryset = queryset.filter(estado__in=['Disponible', 'Alquilado'])
        
        # Capturar parámetros de la URL (GET)
        q = self.request.GET.get('q', '').strip()
        categoria_id = self.request.GET.get('categoria', '')
        estado = self.request.GET.get('estado', '')

        # Filtrar por texto (código, nombre del equipo, número de serie o marca)
        if q:
            queryset = queryset.filter(
                Q(maquinaria__codigo__icontains=q) |
                Q(maquinaria__nombre__icontains=q) |
                Q(numero_serie__icontains=q) |
                Q(maquinaria__marca__nombre__icontains=q)
            )
        
        # Filtrar por categoría
        if categoria_id:
            queryset = queryset.filter(maquinaria__categoria_id=categoria_id)
            
        # Filtrar por estado
        if estado:
            queryset = queryset.filter(estado=estado)
            
        return queryset

    def get_context_data(self, **kwargs):
        """Añade categorías y estados para los filtros del inventario."""
        context = super().get_context_data(**kwargs)
        # Pasamos las categorías y los estados disponibles al template para poblar los selectores
        context['categorias'] = Categoria.objects.all()
        context['estados'] = Unidad.ESTADOS
        # Mantener los valores actuales en el contexto para rellenar el formulario de filtros
        context['request_get'] = self.request.GET
        return context

class MaquinariaCrearView(
    LoginRequiredMixin,
    InventarioRegistroRequiredMixin,
    MaquinariaImagenesMixin,
    CreateView,
):
    form_class = MaquinariaIntegralForm
    template_name = 'inventario/maquinaria_form.html'
    success_url = reverse_lazy('inventario:maquinaria_lista')

    def get_form_kwargs(self):
        """Obtiene los argumentos del formulario para crear una unidad nueva."""
        kwargs = super().get_form_kwargs()
        # En la creación no pasamos ninguna instancia de unidad
        return kwargs

class MaquinariaEditarView(
    LoginRequiredMixin,
    InventarioRegistroRequiredMixin,
    MaquinariaImagenesMixin,
    UpdateView,
):
    model = Unidad
    form_class = MaquinariaIntegralForm
    template_name = 'inventario/maquinaria_form.html'
    success_url = reverse_lazy('inventario:maquinaria_lista')
    pk_url_kwarg = 'unidad_id' # Usaremos el ID de la unidad en la URL

    def get_object(self, queryset=None):
        """Busca la unidad activa y su maquinaria activa para editarlas."""
        return get_object_or_404(
            Unidad.objects.select_related('maquinaria').filter(
                activo=True,
                maquinaria__activo=True,
            ),
            pk=self.kwargs.get(self.pk_url_kwarg),
        )

    def get_form_kwargs(self):
        """Pasa la unidad al formulario integral en lugar de la instancia habitual."""
        kwargs = super().get_form_kwargs()
        # Le pasamos la unidad al form en lugar de 'instance' (como pide nuestro form personalizado)
        kwargs.pop('instance', None)
        kwargs['unidad'] = self.object
        return kwargs

    def get_context_data(self, **kwargs):
        """Incluye la unidad editada en el contexto."""
        context = super().get_context_data(**kwargs)
        context['unidad'] = self.object
        return context

class MaquinariaDetalleView(DetailView):
    model = Unidad
    template_name = 'inventario/maquinaria_detalle.html'
    context_object_name = 'unidad'
    pk_url_kwarg = 'unidad_id' # Coincide con el <int:unidad_id> de la URL

    def get_object(self, queryset=None):
        """Obtiene la unidad y las relaciones necesarias para su ficha."""
        # Optimizamos trayendo la unidad, su maquinaria y la categoría en una sola consulta
        unidades = Unidad.objects.select_related(
            'maquinaria__categoria', 'maquinaria__marca',
        ).prefetch_related(
            'maquinaria__imagenes',
            'maquinaria__comentarios__cliente',
        ).filter(
            activo=True,
            maquinaria__activo=True,
        )
        usuario = self.request.user
        if usuario.is_authenticated and usuario.es_cliente:
            unidades = unidades.filter(estado__in=['Disponible', 'Alquilado'])
        elif not (usuario.is_authenticated and usuario.puede_consultar_maquinaria):
            unidades = unidades.filter(estado='Disponible')
        return get_object_or_404(unidades, pk=self.kwargs.get(self.pk_url_kwarg))

    def get_context_data(self, **kwargs):
        """Prepara comentarios e historiales visibles según el usuario."""
        context = super().get_context_data(**kwargs)
        usuario = self.request.user
        context['comentario_form'] = kwargs.get(
            'comentario_form', MaquinariaComentarioForm()
        )
        context['puede_comentar'] = (
            usuario.is_authenticated and usuario.es_cliente
        )
        context['puede_solicitar_alquiler'] = (
            self.object.estado in ('Disponible', 'Alquilado')
            and (not usuario.is_authenticated or (
                usuario.es_cliente and not usuario.es_administrador
            ))
        )
        if usuario.is_authenticated and usuario.es_administrador:
            solicitudes = list(self.object.solicitudes_alquiler.select_related(
                'cliente', 'presupuesto',
            ).prefetch_related(
                'presupuesto__pagos',
                'presupuesto__reembolsos_deposito',
                'presupuesto__reembolsos_renta',
            ).order_by('-fecha_inicio', '-id'))

            for solicitud in solicitudes:
                solicitud.total_contratado = 0
                solicitud.mora_mostrar = 0
                solicitud.total_pagado = 0
                solicitud.total_reembolsado = 0
                solicitud.recaudado_neto = 0
                presupuesto = getattr(solicitud, 'presupuesto', None)
                if presupuesto is None:
                    continue

                solicitud.total_contratado = presupuesto.importe_total_actual
                solicitud.mora_mostrar = presupuesto.mora_aplicable
                solicitud.total_pagado = sum(
                    pago.monto for pago in presupuesto.pagos.all()
                )
                solicitud.total_reembolsado = sum(
                    reembolso.monto
                    for reembolso in presupuesto.reembolsos_deposito.all()
                ) + sum(
                    reembolso.monto
                    for reembolso in presupuesto.reembolsos_renta.all()
                )
                solicitud.recaudado_neto = (
                    solicitud.total_pagado - solicitud.total_reembolsado
                )

            context['historial_solicitudes'] = solicitudes
            context['total_recaudado_maquinaria'] = sum(
                solicitud.recaudado_neto for solicitud in solicitudes
            )

        if usuario.is_authenticated and (usuario.es_administrador or usuario.es_tecnico):
            mantenimientos = self.object.mantenimientos.select_related(
                'tecnico', 'registrado_por',
            ).prefetch_related(
                'registros_trabajo__tecnico',
            ).order_by('-fecha', '-id')
            context['historial_mantenimientos'] = list(mantenimientos)
            context['total_invertido_mantenimiento'] = sum(
                mantenimiento.costo
                for mantenimiento in context['historial_mantenimientos']
            )
        return context

    def post(self, request, *args, **kwargs):
        """Valida y registra un comentario de un cliente sobre la maquinaria."""
        self.object = self.get_object()
        if not request.user.is_authenticated or not request.user.es_cliente:
            raise PermissionDenied(
                'Solo los clientes pueden comentar sobre la maquinaria.'
            )

        form = MaquinariaComentarioForm(request.POST)
        if form.is_valid():
            comentario = form.save(commit=False)
            comentario.maquinaria = self.object.maquinaria
            comentario.cliente = request.user
            comentario.save()
            messages.success(request, 'Tu comentario se publicó correctamente.')
            return redirect('inventario:maquinaria_detalle', unidad_id=self.object.pk)

        return self.render_to_response(
            self.get_context_data(comentario_form=form)
        )


class MaquinariaEliminarView(LoginRequiredMixin, InventarioRegistroRequiredMixin, View):
    http_method_names = ['get', 'post', 'head', 'options']

    def get(self, request, unidad_id):
        """Presenta la confirmación de retiro de una unidad activa."""
        unidad = get_object_or_404(
            Unidad.objects.select_related('maquinaria__categoria'),
            pk=unidad_id,
            activo=True,
            maquinaria__activo=True,
        )
        origen = request.GET.get('origen')
        if origen == 'detalle':
            cancelar_url = reverse('inventario:maquinaria_detalle', args=[unidad.pk])
        elif origen == 'editar':
            cancelar_url = reverse('inventario:maquinaria_editar', args=[unidad.pk])
        else:
            cancelar_url = reverse('inventario:maquinaria_lista')
        return render(request, 'inventario/maquinaria_confirmar_eliminar.html', {
            'unidad': unidad,
            'cancelar_url': cancelar_url,
        })

    @transaction.atomic
    def post(self, request, unidad_id):
        """Procesa el retiro de la maquinaria y sus unidades activas."""
        unidad = get_object_or_404(
            Unidad.objects.select_for_update().select_related('maquinaria'),
            pk=unidad_id,
            activo=True,
            maquinaria__activo=True,
        )
        maquinaria = unidad.maquinaria
        maquinaria.activo = False
        maquinaria.save(update_fields=['activo'])
        maquinaria.unidades.update(activo=False)

        messages.success(
            request,
            f'La maquinaria {maquinaria.codigo} se retiró del inventario. '
            'Sus registros se conservaron y podrá reactivarse con el mismo código.',
        )
        return redirect('inventario:maquinaria_lista')

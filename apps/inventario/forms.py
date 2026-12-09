from django import forms
from django.db import transaction
from django.core.exceptions import ValidationError
from django.forms import inlineformset_factory
from apps.alquileres.bloqueos import bloquear_unidad
from apps.form_utils import GroupedIntegerField, GroupedIntegerWidget
from .models import (
    Categoria,
    Maquinaria,
    MaquinariaComentario,
    MaquinariaImagen,
    Unidad,
)


class MaquinariaComentarioForm(forms.ModelForm):
    class Meta:
        model = MaquinariaComentario
        fields = ['texto']
        widgets = {
            'texto': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'maxlength': 1000,
                'placeholder': 'Comparte tu experiencia con esta maquinaria...',
            }),
        }


class MaquinariaImagenForm(forms.ModelForm):
    class Meta:
        model = MaquinariaImagen
        fields = ['imagen', 'texto_alternativo']
        widgets = {
            'imagen': forms.ClearableFileInput(attrs={
                'class': 'form-control',
                'accept': 'image/*',
            }),
            'texto_alternativo': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Descripción breve de la imagen',
            }),
        }

    def clean_imagen(self):
        """Rechaza imágenes individuales que superen los 5 MB."""
        imagen = self.cleaned_data.get('imagen')
        if imagen and imagen.size > 5 * 1024 * 1024:
            raise ValidationError('Cada imagen debe pesar 5 MB o menos.')
        return imagen


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        """Valida cada imagen recibida y devuelve la lista de imágenes."""
        if not data:
            return []
        if not isinstance(data, (list, tuple)):
            data = [data]

        imagenes = []
        for archivo in data:
            imagen = super().clean(archivo, initial)
            if imagen.size > 5 * 1024 * 1024:
                raise ValidationError('Cada imagen debe pesar 5 MB o menos.')
            imagenes.append(imagen)
        return imagenes


MaquinariaImagenFormSet = inlineformset_factory(
    Maquinaria,
    MaquinariaImagen,
    form=MaquinariaImagenForm,
    extra=2,
    can_delete=True,
    max_num=8,
    validate_max=True,
)

class MaquinariaIntegralForm(forms.ModelForm):
    imagen_principal = forms.ImageField(
        label='Imagen principal',
        required=False,
        widget=forms.ClearableFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/*',
        }),
    )
    texto_alternativo_principal = forms.CharField(
        label='Descripción accesible (opcional)',
        required=False,
        max_length=160,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Descripción breve de la imagen principal',
        }),
    )
    imagenes_adicionales = MultipleImageField(
        label='Imágenes adicionales',
        required=False,
        widget=MultipleFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/*',
        }),
    )

    # --- Campos inyectados para la Unidad Física ---
    numero_serie = forms.CharField(label='Número de serie', max_length=50, widget=forms.TextInput(attrs={'class': 'form-control'}))
    estado = forms.ChoiceField(label='Estado', choices=Unidad.ESTADOS, initial='Disponible', widget=forms.Select(attrs={'class': 'form-select'}))
    horas_uso = GroupedIntegerField(
        label='Horas de uso',
        max_value=9999999999,
        widget=GroupedIntegerWidget(attrs={'class': 'form-control'}),
    )
    intervalo_mantenimiento_horas = GroupedIntegerField(
        label='Intervalo de mantenimiento preventivo (horas)',
        max_value=9999999999,
        min_value=1,
        required=False,
        empty_value=None,
        help_text='Opcional. Al configurarlo, el próximo servicio se calculará por horómetro.',
        widget=GroupedIntegerWidget(attrs={
            'class': 'form-control',
            'min': '1',
        }),
    )
    fecha_adquisicion = forms.DateField(
        label='Fecha de adquisición',
        required=False,
        widget=forms.DateInput(format='%Y-%m-%d', attrs={'class': 'form-control', 'type': 'date'}),
    )
    anio_fabricacion = forms.IntegerField(
        label='Año de fabricación',
        required=False,
        min_value=1,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'inputmode': 'numeric',
            'pattern': '[0-9]*',
            'autocomplete': 'off',
            'minlength': '4',
            'maxlength': '4',
        }),
    )
    ubicacion_actual = forms.CharField(label='Ubicación actual', max_length=200, widget=forms.TextInput(attrs={'class': 'form-control'}))

    class Meta:
        model = Maquinaria
        fields = [
            'categoria', 'codigo', 'nombre', 'descripcion', 'marca', 'modelo',
            'costo_adquisicion', 'tarifa_diaria', 'tarifa_semanal',
            'tarifa_mensual', 'deposito_garantia'
        ]
        widgets = {
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'codigo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. GRU-001'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Describe las características principales de la maquinaria.',
            }),
            'marca': forms.Select(attrs={'class': 'form-select'}),
            'modelo': forms.TextInput(attrs={'class': 'form-control'}),
            'costo_adquisicion': GroupedIntegerWidget(attrs={'class': 'form-control'}),
            'tarifa_diaria': GroupedIntegerWidget(attrs={'class': 'form-control'}),
            'tarifa_semanal': GroupedIntegerWidget(attrs={'class': 'form-control'}),
            'tarifa_mensual': GroupedIntegerWidget(attrs={'class': 'form-control'}),
            'deposito_garantia': GroupedIntegerWidget(attrs={'class': 'form-control'}),
        }
        field_classes = {
            'costo_adquisicion': GroupedIntegerField,
            'tarifa_diaria': GroupedIntegerField,
            'tarifa_semanal': GroupedIntegerField,
            'tarifa_mensual': GroupedIntegerField,
            'deposito_garantia': GroupedIntegerField,
        }

    def __init__(self, *args, **kwargs):
        """Configura los campos y precarga los datos de la unidad al editar."""
        # Extraemos la instancia de 'unidad' si estamos en modo edición
        self.unidad_instancia = kwargs.pop('unidad', None)
        self.maquinaria_reactivada = None
        
        # Si pasaron una unidad, la instancia de Maquinaria base debe inyectarse en el ModelForm
        if self.unidad_instancia:
            kwargs['instance'] = self.unidad_instancia.maquinaria
            
        super().__init__(*args, **kwargs)
        for nombre in (
            'costo_adquisicion',
            'tarifa_diaria',
            'tarifa_semanal',
            'tarifa_mensual',
            'deposito_garantia',
        ):
            self.fields[nombre].initial = None
            if not self.instance.pk:
                self.initial[nombre] = None

        # Precargar los datos de la unidad si estamos editando
        if self.unidad_instancia:
            self.fields['numero_serie'].initial = self.unidad_instancia.numero_serie
            self.fields['estado'].initial = self.unidad_instancia.estado
            self.fields['horas_uso'].initial = self.unidad_instancia.horas_uso
            self.fields['intervalo_mantenimiento_horas'].initial = (
                self.unidad_instancia.intervalo_mantenimiento_horas
            )
            self.fields['fecha_adquisicion'].initial = self.unidad_instancia.fecha_adquisicion
            self.fields['anio_fabricacion'].initial = self.unidad_instancia.anio_fabricacion
            self.fields['ubicacion_actual'].initial = self.unidad_instancia.ubicacion_actual

    def clean_numero_serie(self):
        """Comprueba la unicidad del número de serie, considerando la unidad editada."""
        numero_serie = self.cleaned_data['numero_serie']
        coincidencias = Unidad.objects.filter(numero_serie__iexact=numero_serie)
        
        if self.unidad_instancia:
            coincidencias = coincidencias.exclude(pk=self.unidad_instancia.pk)
            
        elif coincidencias.exists():
            codigo = self.data.get('codigo', '').strip()
            maquinaria_inactiva = Maquinaria.objects.filter(
                codigo__iexact=codigo,
                activo=False,
                unidades__numero_serie__iexact=numero_serie,
                unidades__activo=False,
            ).first()
            if maquinaria_inactiva:
                coincidencias = coincidencias.exclude(maquinaria=maquinaria_inactiva)

        if coincidencias.exists():
            raise ValidationError('Ya existe otra unidad registrada con este número de serie.')
        return numero_serie

    def clean_imagen_principal(self):
        """Rechaza imágenes principales que superen los 5 MB."""
        imagen = self.cleaned_data.get('imagen_principal')
        if imagen and imagen.size > 5 * 1024 * 1024:
            raise ValidationError('Cada imagen debe pesar 5 MB o menos.')
        return imagen

    def clean_codigo(self):
        """Valida el código de maquinaria y contempla los registros existentes."""
        codigo = self.cleaned_data['codigo'].strip()
        coincidencia = Maquinaria.objects.filter(codigo__iexact=codigo)

        if self.unidad_instancia:
            coincidencia = coincidencia.exclude(pk=self.unidad_instancia.maquinaria_id)

        maquinaria = coincidencia.first()
        if maquinaria:
            if maquinaria.activo or self.unidad_instancia:
                raise ValidationError('Ya existe una maquinaria registrada con este código.')
            self.maquinaria_reactivada = maquinaria
            self.instance = maquinaria

        return codigo

    def clean(self):
        """Normaliza las horas y valida conjuntamente los datos de maquinaria y unidad."""
        cleaned_data = super().clean()
        if not str(self.data.get('horas_uso', '')).strip():
            cleaned_data['horas_uso'] = (
                self.unidad_instancia.horas_uso if self.unidad_instancia else 0
            )
        cantidad_imagenes = bool(cleaned_data.get('imagen_principal'))
        cantidad_imagenes += len(cleaned_data.get('imagenes_adicionales', []))
        if cantidad_imagenes > 8:
            self.add_error(
                'imagenes_adicionales',
                'Puedes cargar un máximo de 8 imágenes en total, incluida la principal.',
            )

        if self.unidad_instancia:
            reserva_activa = self.unidad_instancia.solicitudes_alquiler.filter(
                estado__in=('Pendiente', 'Aprobada'),
                fecha_salida__isnull=True,
            ).exists()
            if (
                reserva_activa
                and cleaned_data.get('estado') != self.unidad_instancia.estado
            ):
                self.add_error(
                    'estado',
                    'No se puede cambiar el estado mientras haya una solicitud '
                    'pendiente o aprobada sin entregar.',
                )
        if self.unidad_instancia and cleaned_data.get('estado') not in (None, 'Alquilado'):
            if self.unidad_instancia.solicitudes_alquiler.filter(
                fecha_salida__isnull=False, fecha_retorno__isnull=True,
            ).exists():
                self.add_error('estado', 'La unidad tiene una entrega pendiente. Registra su retorno para cambiar el estado.')
        tarifa_diaria = cleaned_data.get('tarifa_diaria')
        tarifa_semanal = cleaned_data.get('tarifa_semanal')
        tarifa_mensual = cleaned_data.get('tarifa_mensual')

        if (
            tarifa_diaria is not None
            and tarifa_semanal is not None
            and tarifa_diaria >= tarifa_semanal
        ):
            self.add_error(
                'tarifa_semanal',
                'La tarifa semanal debe ser mayor que la tarifa diaria.',
            )

        if (
            tarifa_semanal is not None
            and tarifa_mensual is not None
            and tarifa_semanal >= tarifa_mensual
        ):
            self.add_error(
                'tarifa_mensual',
                'La tarifa mensual debe ser mayor que la tarifa semanal.',
            )

        return cleaned_data

    def _validar_horometro(self, unidad):
        """Impide reducir la lectura del horómetro de una unidad existente."""
        if self.cleaned_data['horas_uso'] < unidad.horas_uso:
            raise ValidationError({
                'horas_uso': (
                    f'El horómetro no puede ser menor que la lectura actual '
                    f'de la unidad ({unidad.horas_uso} h). Actualiza el formulario.'
                ),
            })

    def _guardar_intervalo_mantenimiento(self, unidad):
        """Actualiza el intervalo y la próxima lectura de mantenimiento de la unidad."""
        intervalo = self.cleaned_data['intervalo_mantenimiento_horas']
        if intervalo is None:
            unidad.intervalo_mantenimiento_horas = None
            unidad.proximo_mantenimiento_horas = None
            return

        if (
            unidad.intervalo_mantenimiento_horas != intervalo
            or unidad.proximo_mantenimiento_horas is None
        ):
            unidad.proximo_mantenimiento_horas = unidad.horas_uso + intervalo
        unidad.intervalo_mantenimiento_horas = intervalo

    @transaction.atomic
    def save(self, commit=True):
        """Guarda la maquinaria y su unidad, validando la lectura y el mantenimiento."""
        unidad_bloqueada = None
        if commit and self.unidad_instancia:
            unidad_bloqueada = bloquear_unidad(pk=self.unidad_instancia.pk)
            self._validar_horometro(unidad_bloqueada)
            unidad_bloqueada.estado = self.cleaned_data['estado']
            unidad_bloqueada.clean()
        if self.maquinaria_reactivada:
            self.instance.activo = True

        # Guardar la Maquinaria (ModelForm nativo)
        maquinaria = super().save(commit=commit)
        
        if commit:
            # Crear o actualizar la Unidad física
            if self.unidad_instancia:
                unidad = unidad_bloqueada
                unidad.numero_serie = self.cleaned_data['numero_serie']
                unidad.estado = self.cleaned_data['estado']
                unidad.horas_uso = self.cleaned_data['horas_uso']
                self._guardar_intervalo_mantenimiento(unidad)
                unidad.fecha_adquisicion = self.cleaned_data['fecha_adquisicion']
                unidad.anio_fabricacion = self.cleaned_data['anio_fabricacion']
                unidad.ubicacion_actual = self.cleaned_data['ubicacion_actual']
                unidad.save()
            else:
                unidad = Unidad.objects.filter(
                    maquinaria=maquinaria,
                    numero_serie__iexact=self.cleaned_data['numero_serie'],
                ).first()
                if unidad:
                    unidad = bloquear_unidad(pk=unidad.pk)
                    self._validar_horometro(unidad)
                    unidad.activo = True
                    unidad.estado = self.cleaned_data['estado']
                    unidad.horas_uso = self.cleaned_data['horas_uso']
                    self._guardar_intervalo_mantenimiento(unidad)
                    unidad.fecha_adquisicion = self.cleaned_data['fecha_adquisicion']
                    unidad.anio_fabricacion = self.cleaned_data['anio_fabricacion']
                    unidad.ubicacion_actual = self.cleaned_data['ubicacion_actual']
                    unidad.clean()
                    unidad.save()
                else:
                    Unidad.objects.create(
                        maquinaria=maquinaria,
                        numero_serie=self.cleaned_data['numero_serie'],
                        estado=self.cleaned_data['estado'],
                        horas_uso=self.cleaned_data['horas_uso'],
                        intervalo_mantenimiento_horas=(
                            self.cleaned_data['intervalo_mantenimiento_horas']
                        ),
                        proximo_mantenimiento_horas=(
                            self.cleaned_data['horas_uso']
                            + self.cleaned_data['intervalo_mantenimiento_horas']
                            if self.cleaned_data['intervalo_mantenimiento_horas'] is not None
                            else None
                        ),
                        fecha_adquisicion=self.cleaned_data['fecha_adquisicion'],
                        anio_fabricacion=self.cleaned_data['anio_fabricacion'],
                        ubicacion_actual=self.cleaned_data['ubicacion_actual']
                    )
        return maquinaria

class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ['nombre', 'descripcion']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Grúas, Excavadoras, etc.'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Breve descripción de la categoría'}),
        }

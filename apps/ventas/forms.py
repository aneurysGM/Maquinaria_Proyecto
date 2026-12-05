from django import forms

from apps.form_utils import GroupedIntegerField, GroupedIntegerWidget
from .models import (
    CuentaBancariaEmpresa,
    PagoAlquiler,
    ReembolsoDeposito,
    ReembolsoRenta,
    TransferenciaPago,
)


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        """Valida una o varias imágenes y devuelve la lista de comprobantes."""
        if not data and not self.required:
            return []
        if not data:
            raise forms.ValidationError('Debes subir al menos un comprobante.')
        archivos = data if isinstance(data, (list, tuple)) else [data]
        if len(archivos) > 5:
            raise forms.ValidationError('Puedes subir hasta 5 comprobantes.')
        imagenes = []
        for archivo in archivos:
            imagen = super().clean(archivo, initial)
            if imagen.size > 5 * 1024 * 1024:
                raise forms.ValidationError('Cada comprobante debe pesar 5 MB o menos.')
            imagenes.append(imagen)
        return imagenes


class CuentaBancariaEmpresaForm(forms.ModelForm):
    class Meta:
        model = CuentaBancariaEmpresa
        fields = ['banco', 'titular', 'tipo_cuenta', 'numero_cuenta']
        labels = {
            'banco': 'Banco',
            'titular': 'Titular de la cuenta',
            'tipo_cuenta': 'Tipo de cuenta',
            'numero_cuenta': 'Número de cuenta',
        }

    def __init__(self, *args, **kwargs):
        """Configura los estilos y el modo de entrada de la cuenta bancaria."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'
        self.fields['numero_cuenta'].widget.attrs['inputmode'] = 'numeric'


class TransferenciaPagoForm(forms.ModelForm):
    comprobantes = MultipleImageField(
        label='Comprobantes de la transferencia',
        widget=MultipleFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/*',
            'multiple': True,
        }),
    )
    comprobantes_adicionales = MultipleImageField(
        label='Comprobantes del segundo concepto',
        required=False,
        widget=MultipleFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/*',
            'multiple': True,
        }),
    )

    def __init__(self, *args, presupuesto=None, **kwargs):
        """Ofrece los conceptos de transferencia según los saldos del presupuesto."""
        super().__init__(*args, **kwargs)
        self.presupuesto = presupuesto
        opciones = []
        renta = presupuesto.renta_pendiente if presupuesto else 0
        deposito = presupuesto.deposito_pendiente if presupuesto else 0
        if renta and deposito:
            opciones.append(('total', 'Pago total: renta + depósito'))
        if renta:
            opciones.append(('renta', f'Pagar solo la renta (RD${renta:,})'))
        if deposito:
            opciones.append((
                'deposito',
                f'Pagar solo el depósito (RD${deposito:,})',
            ))
        self.fields['concepto'].choices = opciones
        if opciones:
            self.fields['concepto'].initial = opciones[0][0]

    class Meta:
        model = TransferenciaPago
        fields = ['concepto', 'referencia']
        labels = {
            'concepto': 'Selecciona qué vas a transferir',
            'referencia': 'Referencia bancaria (opcional)',
        }
        widgets = {
            'concepto': forms.RadioSelect(),
            'referencia': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def clean(self):
        """Valida los comprobantes requeridos y el límite total de archivos."""
        cleaned_data = super().clean()
        concepto = cleaned_data.get('concepto')
        renta = self.presupuesto.renta_pendiente if self.presupuesto else 0
        deposito = self.presupuesto.deposito_pendiente if self.presupuesto else 0
        adicionales = cleaned_data.get('comprobantes_adicionales') or []
        if (
            concepto in ('renta', 'deposito')
            and renta
            and deposito
            and not adicionales
        ):
            faltante = 'depósito' if concepto == 'renta' else 'renta'
            self.add_error(
                'comprobantes_adicionales',
                f'Agrega el comprobante correspondiente al {faltante} para enviar ambos pagos juntos.',
            )
        total_comprobantes = (
            len(cleaned_data.get('comprobantes') or []) + len(adicionales)
        )
        if total_comprobantes > 5:
            self.add_error(
                'comprobantes_adicionales',
                'Entre ambos conceptos puedes subir hasta 5 comprobantes.',
            )
        return cleaned_data


class ComprobantesAdicionalesForm(forms.Form):
    comprobantes = MultipleImageField(
        label='Agregar comprobantes',
        widget=MultipleFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/*',
            'multiple': True,
        }),
    )


class ComprobanteReemplazoForm(forms.Form):
    imagen = forms.ImageField(label='Imagen corregida')

    def clean_imagen(self):
        """Rechaza comprobantes de reemplazo mayores de 5 MB."""
        imagen = self.cleaned_data['imagen']
        if imagen.size > 5 * 1024 * 1024:
            raise forms.ValidationError('El comprobante debe pesar 5 MB o menos.')
        return imagen


class RevisionTransferenciaForm(forms.Form):
    observacion = forms.CharField(
        label='Observación para el cliente',
        max_length=1000,
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Indica qué debe corregir o volver a subir el cliente.',
        }),
    )

    def clean_observacion(self):
        """Elimina espacios exteriores de la observación de revisión."""
        return self.cleaned_data['observacion'].strip()


class MotivosReservaForm(forms.Form):
    use_required_attribute = False
    def __init__(self, afectadas, *args, **kwargs):
        """Añade campos de motivo para cada solicitud afectada por la reserva."""
        super().__init__(*args, **kwargs)
        for solicitud in afectadas:
            self.fields[f'motivo_{solicitud.pk}'] = forms.CharField(
                label='Motivo para el cliente', max_length=1000,
                widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            )


class PagoAlquilerForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        """Deja el monto inicial vacío al crear un pago."""
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial['monto'] = None

    class Meta:
        model = PagoAlquiler
        fields = ['concepto', 'monto', 'metodo', 'referencia']
        widgets = {
            'concepto': forms.Select(attrs={'class': 'form-select'}),
            'monto': GroupedIntegerWidget(attrs={'class': 'form-control', 'min': '0'}),
            'metodo': forms.Select(attrs={'class': 'form-select'}),
            'referencia': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Número de recibo o referencia (opcional)',
            }),
        }
        field_classes = {'monto': GroupedIntegerField}


class ReembolsoDepositoForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        """Deja el monto inicial vacío al crear un reembolso de depósito."""
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial['monto'] = None

    class Meta:
        model = ReembolsoDeposito
        fields = ['monto', 'metodo', 'referencia']
        widgets = {
            'monto': GroupedIntegerWidget(attrs={'class': 'form-control', 'min': '0'}),
            'metodo': forms.Select(attrs={'class': 'form-select'}),
            'referencia': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Número de recibo o referencia (opcional)',
            }),
        }
        field_classes = {'monto': GroupedIntegerField}


class ReembolsoRentaForm(ReembolsoDepositoForm):
    class Meta(ReembolsoDepositoForm.Meta):
        model = ReembolsoRenta

from django import forms
from django.contrib.auth.forms import PasswordChangeForm

from apps.cuentas.models import DireccionCliente, UsuarioPersonalizado
from .models import DatosSoporte


class DatosSoporteForm(forms.ModelForm):
    class Meta:
        model = DatosSoporte
        fields = ('telefono', 'whatsapp', 'correo', 'horario_atencion')
        help_texts = {
            'telefono': 'Para República Dominicana puedes usar 10 dígitos. Para otros países incluye + y el código de país.',
            'whatsapp': 'Usa un número con WhatsApp. Para otros países incluye + y el código de país.',
        }
        widgets = {
            'telefono': forms.TextInput(attrs={'type': 'tel', 'autocomplete': 'tel'}),
            'whatsapp': forms.TextInput(attrs={'type': 'tel'}),
            'correo': forms.EmailInput(attrs={'autocomplete': 'email'}),
            'horario_atencion': forms.TextInput(),
        }

    def __init__(self, *args, **kwargs):
        """Aplica el estilo del formulario a los campos de soporte."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'


class DireccionClienteForm(forms.ModelForm):
    class Meta:
        model = DireccionCliente
        fields = ('nombre', 'direccion', 'referencia')
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Obra en San Luis'}),
            'direccion': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 3,
                'placeholder': 'Calle, número, sector, municipio y provincia',
                'autocomplete': 'street-address',
            }),
            'referencia': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }


class MiPerfilForm(forms.ModelForm):
    class Meta:
        model = UsuarioPersonalizado
        fields = ('first_name', 'last_name', 'telefono')
        labels = {'first_name': 'Nombre', 'last_name': 'Apellido', 'telefono': 'Teléfono'}
        widgets = {
            'first_name': forms.TextInput(attrs={'autocomplete': 'given-name'}),
            'last_name': forms.TextInput(attrs={'autocomplete': 'family-name'}),
            'telefono': forms.TextInput(attrs={'autocomplete': 'tel'}),
        }

    def __init__(self, *args, **kwargs):
        """Aplica el estilo del formulario a los campos del perfil."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'


class CambioCorreoForm(forms.Form):
    correo_nuevo = forms.EmailField(
        label='Correo nuevo', max_length=254,
        widget=forms.EmailInput(attrs={'class': 'form-control', 'autocomplete': 'email'}),
    )
    contrasena_actual = forms.CharField(
        label='Contraseña actual del sistema', strip=False,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control', 'autocomplete': 'current-password',
        }),
    )

    def __init__(self, *args, usuario, **kwargs):
        """Asocia el usuario cuyo correo se pretende cambiar."""
        super().__init__(*args, **kwargs)
        self.usuario = usuario

    def clean_correo_nuevo(self):
        """Normaliza el correo y rechaza el actual o uno ya registrado."""
        correo = self.cleaned_data['correo_nuevo'].lower()
        if correo.casefold() == self.usuario.email.casefold():
            raise forms.ValidationError('Escribe un correo diferente del actual.')
        if UsuarioPersonalizado.objects.filter(email__iexact=correo).exists():
            raise forms.ValidationError('Ese correo ya está registrado.')
        return correo

    def clean_contrasena_actual(self):
        """Verifica la contrase?a actual antes del cambio de correo."""
        contrasena = self.cleaned_data['contrasena_actual']
        if not self.usuario.check_password(contrasena):
            raise forms.ValidationError('La contraseña actual es incorrecta.')
        return contrasena


class CambioContrasenaForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        """Aplica el estilo del formulario a los campos de contrase?a."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'

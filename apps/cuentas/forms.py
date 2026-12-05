from django import forms
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm, UserCreationForm

from .models import UsuarioPersonalizado


class CorreoAuthenticationForm(AuthenticationForm):
    username = forms.EmailField(
        label='Correo electrónico',
        widget=forms.EmailInput(attrs={
            'autofocus': True,
            'autocomplete': 'email',
            'placeholder': 'nombre@correo.com',
        }),
    )


class RecuperarContrasenaForm(forms.Form):
    email = forms.EmailField(
        label='Correo electrónico registrado',
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'autocomplete': 'email',
            'placeholder': 'nombre@correo.com',
            'autofocus': True,
        }),
    )


class VerificarCodigoRecuperacionForm(forms.Form):
    codigo = forms.CharField(
        label='Código de verificación',
        min_length=6,
        max_length=6,
        widget=forms.TextInput(attrs={
            'class': 'form-control text-center fs-4',
            'autocomplete': 'one-time-code',
            'inputmode': 'numeric',
            'pattern': '[0-9]{6}',
            'maxlength': '6',
            'autofocus': True,
        }),
    )

    def clean_codigo(self):
        """Rechaza c?digos que no est?n formados por d?gitos ASCII."""
        codigo = self.cleaned_data['codigo'].strip()
        if not codigo.isascii() or not codigo.isdigit():
            raise forms.ValidationError('El código debe contener seis números.')
        return codigo


class NuevaContrasenaRecuperacionForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        """Configura el estilo y autocompletado de los campos de contrase?a nueva."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'
            field.widget.attrs['autocomplete'] = 'new-password'


class RegistroClienteForm(UserCreationForm):
    """
    Formulario de registro para nuevos clientes que captura correo, 
    teléfono, nombre, apellido y contraseña.
    """
    first_name = forms.CharField(
        label='Nombre',
        max_length=150,
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tu nombre'})
    )
    last_name = forms.CharField(
        label='Apellido',
        max_length=150,
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tu apellido'})
    )
    email = forms.EmailField(
        label='Correo electrónico',
        required=True,
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'nombre@correo.com'})
    )
    telefono = forms.CharField(
        label='Teléfono',
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '(809) 000-0000'})
    )
    class Meta(UserCreationForm.Meta):
        model = UsuarioPersonalizado
        fields = ('first_name', 'last_name', 'email', 'telefono')
        widgets = {
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
        }

    def save(self, commit=True):
        """Asigna privilegios al primer usuario o el rol de cliente y guarda si se solicita."""
        user = super().save(commit=False)
        
        # Comprobamos si es el primer usuario registrado en todo el sistema
        if not UsuarioPersonalizado.objects.exists():
            user.rol = 'Administrador'
            user.is_staff = True
            user.is_superuser = True
        else:
            user.rol = 'Cliente'
            
        if commit:
            user.save()
            self.save_m2m()
        return user
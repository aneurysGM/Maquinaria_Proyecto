import re
from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.db import models


def validar_numero_soporte(valor):
    """Valida los caracteres y la longitud de un n?mero de contacto."""
    digitos = re.sub(r'[^0-9]', '', valor)
    if not re.fullmatch(r'\+?[0-9() .-]+', valor) or not 7 <= len(digitos) <= 15:
        raise ValidationError('Escribe un número de 7 a 15 dígitos; puedes usar +, espacios, paréntesis y guiones.')


def numero_para_enlace(valor):
    """Extrae los d?gitos y a?ade el c?digo dominicano cuando corresponde."""
    digitos = re.sub(r'[^0-9]', '', valor)
    # Los números dominicanos de diez dígitos usan el código de país 1.
    if len(digitos) == 10 and not valor.startswith('+'):
        digitos = '1' + digitos
    return digitos


class DatosSoporte(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    telefono = models.CharField('Teléfono', max_length=40, default='(809) 000-0000', validators=[validar_numero_soporte])
    whatsapp = models.CharField('WhatsApp', max_length=40, default='(809) 000-0000', validators=[validar_numero_soporte])
    correo = models.EmailField('Correo', max_length=254, default='soporte@maquirent.com')
    horario_atencion = models.CharField(
        'Horario de atención', max_length=250,
        default='Lunes a sábado, 7:00 a. m. – 6:00 p. m.',
    )

    class Meta:
        verbose_name = 'datos de soporte'
        verbose_name_plural = 'datos de soporte'
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name='datos_soporte_registro_unico'),
        ]

    @classmethod
    def obtener(cls):
        # Mantiene los valores iniciales incluso después de vaciar la base de datos.
        """Obtiene los datos guardados o una instancia con valores iniciales."""
        return cls.objects.filter(pk=1).first() or cls(pk=1)

    @property
    def telefono_url(self):
        """Devuelve un enlace telef?nico con el n?mero normalizado."""
        return f'tel:+{numero_para_enlace(self.telefono)}'

    @property
    def whatsapp_url(self):
        """Devuelve un enlace de WhatsApp con el n?mero normalizado."""
        return f'https://wa.me/{numero_para_enlace(self.whatsapp)}'

    @property
    def correo_url(self):
        """Devuelve un enlace de correo con la direcci?n codificada."""
        return f'mailto:{quote(self.correo, safe="@")}'

    def __str__(self):
        """Devuelve el nombre legible de la configuraci?n de soporte."""
        return 'Datos de soporte'

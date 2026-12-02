import re
from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.db import models


def validar_numero_soporte(valor):
    digitos = re.sub(r'[^0-9]', '', valor)
    if not re.fullmatch(r'\+?[0-9() .-]+', valor) or not 7 <= len(digitos) <= 15:
        raise ValidationError('Escribe un número de 7 a 15 dígitos; puedes usar +, espacios, paréntesis y guiones.')


def numero_para_enlace(valor):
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
        return cls.objects.filter(pk=1).first() or cls(pk=1)

    @property
    def telefono_url(self):
        return f'tel:+{numero_para_enlace(self.telefono)}'

    @property
    def whatsapp_url(self):
        return f'https://wa.me/{numero_para_enlace(self.whatsapp)}'

    @property
    def correo_url(self):
        return f'mailto:{quote(self.correo, safe="@")}'

    def __str__(self):
        return 'Datos de soporte'

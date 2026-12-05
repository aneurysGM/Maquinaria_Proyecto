from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.core.exceptions import ValidationError

from apps.cuentas.correos import configuracion_correo_disponible, enviar_correo


class Command(BaseCommand):
    help = 'Verifica SMTP enviando un correo de prueba a la dirección indicada.'

    def add_arguments(self, parser):
        """A?ade el destinatario obligatorio del correo de prueba."""
        parser.add_argument('destinatario')

    def handle(self, *args, **options):
        """Valida la configuraci?n y env?a un correo de prueba o informa el error."""
        destinatario = options['destinatario'].strip()
        try:
            validate_email(destinatario)
        except ValidationError as error:
            raise CommandError('El destinatario no es un correo válido.') from error

        if not configuracion_correo_disponible():
            raise CommandError(
                'Falta configurar SMTP. Agrega EMAIL_HOST_PASSWORD al archivo .env '
                'con una contraseña de aplicación de Gmail.'
            )

        if not enviar_correo(
            destinatario,
            'Prueba de correo MaquiRent',
            'El envío SMTP de MaquiRent funciona correctamente.',
        ):
            raise CommandError('SMTP rechazó el correo. Revisa el error en el registro.')

        self.stdout.write(
            self.style.SUCCESS(f'Correo de prueba enviado correctamente a {destinatario}.')
        )

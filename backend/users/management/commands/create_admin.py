import os
from django.core.management.base import BaseCommand
from users.models import CustomUser


class Command(BaseCommand):
    help = 'Creates an admin user non-interactively if it does not exist'

    def handle(self, *args, **options):
        # We provide a default email for the bunker, but it can be changed via environment variables.
        email = os.environ.get('DJANGO_SUPERUSER_EMAIL', 'info@simbionte.net')
        password = os.environ.get('DJANGO_SUPERUSER_PASSWORD')

        if not password:
            self.stdout.write(self.style.WARNING(  # type: ignore[attr-defined]
                "Saltando creación de superusuario: La variable DJANGO_SUPERUSER_PASSWORD "
                "no está configurada en Railway."
            ))
            return

        if not CustomUser.objects.filter(email=email).exists():
            CustomUser.objects.create_superuser(email=email, password=password)
            self.stdout.write(self.style.SUCCESS(  # type: ignore[attr-defined]
                f'Superusuario "{email}" creado exitosamente.'
            ))
        else:
            self.stdout.write(self.style.WARNING(  # type: ignore[attr-defined]
                f'El superusuario "{email}" ya existe. Saltando creación.'
            ))

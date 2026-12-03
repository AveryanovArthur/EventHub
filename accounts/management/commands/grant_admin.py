from django.core.management.base import BaseCommand, CommandError

from accounts.models import User, UserRole, UserRoleAssignment
from accounts.services import normalize_email


class Command(BaseCommand):
    help = 'Grants the Admin role to an already registered account.'

    def add_arguments(self, parser):
        parser.add_argument('email')

    def handle(self, *args, **options):
        email = normalize_email(options['email'])
        user = User.objects.filter(email=email).first()
        if user is None:
            raise CommandError(f"No account with email '{email}' exists.")
        _, created = UserRoleAssignment.objects.get_or_create(user=user, role=UserRole.ADMIN)
        self.stdout.write(f"Admin role {'granted to' if created else 'already assigned to'} {email}.")
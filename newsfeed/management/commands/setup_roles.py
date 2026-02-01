"""Management command to set up user roles and permissions.

Run this after initial migration to ensure the Reader, Journalist, and
Editor groups exist with their correct permissions. Safe to run multiple
times; it won't duplicate anything.

Usage::

    python manage.py setup_roles
"""

from django.core.management.base import BaseCommand
from newsfeed.roles import setup_roles_and_permissions


class Command(BaseCommand):
    help = "Create default user groups and assign permissions for the news app"

    def handle(self, *args, **options):
        setup_roles_and_permissions()
        self.stdout.write(self.style.SUCCESS("Roles and permissions have been set up."))

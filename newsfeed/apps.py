"""Django app configuration for the newsfeed app.

Handles app-level setup including connecting post-migrate signals to
automatically configure roles and permissions, and importing signal
handlers when the app is ready.
"""

from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _post_migrate_setup(sender, **kwargs):
    # Avoid circular import at module import time
    from .roles import setup_roles_and_permissions

    try:
        setup_roles_and_permissions()
    except Exception:
        # During initial migrations, auth tables might not exist yet; ignore and let
        # management command handle it or next migrate run will set them up.
        pass


class NewsfeedConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "newsfeed"

    def ready(self):
        post_migrate.connect(_post_migrate_setup, sender=self)
        # Import signals to register receivers
        try:
            from . import signals  # noqa: F401
        except Exception:
            # Signals may import models; during initial migrations this can fail. Safe to ignore.
            pass

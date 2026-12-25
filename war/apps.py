from django.apps import AppConfig


class WarConfig(AppConfig):
    name = "war"
    verbose_name = "Krieg"

    def ready(self):
        from . import signals  # noqa: F401

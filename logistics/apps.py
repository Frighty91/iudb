from django.apps import AppConfig
from django.db import connection
from django.db.models.signals import post_migrate

def _ensure_schema(sender, **kwargs):
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA table_info(accounts_user)")
        cols = {row[1] for row in cursor.fetchall()}
        if cols and "visibility_range" not in cols:
            cursor.execute("ALTER TABLE accounts_user ADD COLUMN visibility_range integer NULL")

class LogisticsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "logistics"

    def ready(self):
        post_migrate.connect(_ensure_schema, sender=self)

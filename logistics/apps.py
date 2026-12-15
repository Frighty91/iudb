from django.apps import AppConfig
from django.db import connection

def _ensure_schema():
    try:
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA table_info(accounts_user)")
            cols = {row[1] for row in cursor.fetchall()}
            if cols and "visibility_range" not in cols:
                cursor.execute("ALTER TABLE accounts_user ADD COLUMN visibility_range integer NULL")

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS logistics_offer (
                    id integer NOT NULL PRIMARY KEY AUTOINCREMENT,
                    origin varchar(20) NOT NULL,
                    note text NOT NULL,
                    status varchar(10) NOT NULL,
                    created_at datetime NOT NULL,
                    closed_at datetime NULL,
                    provider_id bigint NOT NULL REFERENCES accounts_user(id)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS logistics_offerline (
                    id integer NOT NULL PRIMARY KEY AUTOINCREMENT,
                    quantity bigint unsigned NOT NULL,
                    offer_id bigint NOT NULL REFERENCES logistics_offer(id),
                    resource_id bigint NULL REFERENCES techtree_resource(id),
                    ship_id bigint NULL REFERENCES techtree_techitem(id)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS logistics_offerclaim (
                    id integer NOT NULL PRIMARY KEY AUTOINCREMENT,
                    recipient_name varchar(100) NOT NULL,
                    target varchar(20) NOT NULL,
                    quantity bigint unsigned NOT NULL,
                    created_at datetime NOT NULL,
                    claimer_id bigint NOT NULL REFERENCES accounts_user(id),
                    line_id bigint NOT NULL REFERENCES logistics_offerline(id)
                )
                """
            )
    except Exception:
        pass

class LogisticsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "logistics"

    def ready(self):
        _ensure_schema()

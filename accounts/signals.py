from axes.signals import user_locked_out
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.db.models.signals import m2m_changed
from django.dispatch import receiver

from core.net import client_ip

from .models import AuditEvent, User, log_audit


@receiver(user_logged_in)
def log_login(sender, request, user, **kwargs):
    AuditEvent.log(request, "account.login", f"{user.username} angemeldet", user=user)


# Failed logins and lockouts only go to the application log, not to the audit table: a password
# guesser must not be able to fill the database. django-axes keeps its own attempt records.


def _attempted_username(credentials) -> str:
    return str((credentials or {}).get("username", ""))[:150]


@receiver(user_login_failed)
def log_login_failed(sender, credentials, request=None, **kwargs):
    username = _attempted_username(credentials)
    ip = client_ip(request) if request is not None else ""
    log_audit("account.login_failed", user=username, ip=ip, msg=f"Anmeldung fehlgeschlagen: {username}")


@receiver(user_locked_out)
def log_locked_out(sender, request=None, username=None, ip_address=None, **kwargs):
    ip = ip_address or (client_ip(request) if request is not None else "")
    log_audit("account.locked_out", user=username or "", ip=ip, msg=f"Anmeldung gesperrt: {username or ''}")


@receiver(m2m_changed, sender=User.roles.through)
def forget_cached_roles(sender, instance, **kwargs):
    """User._role_list caches the roles per user object: drop it when they change."""
    if isinstance(instance, User):
        instance.__dict__.pop("_roles_cache", None)

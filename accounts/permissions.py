from functools import wraps

from django.core.exceptions import PermissionDenied


def admin_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_alliance_admin:
            raise PermissionDenied("Nur für Admins.")
        return view(request, *args, **kwargs)

    return wrapper


def permission_flag_required(flag: str, message: str = "Keine Berechtigung für diesen Bereich."):
    """Prüft, ob mindestens eine zugewiesene Rolle des Nutzers das jeweilige Recht besitzt."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated or not request.user.has_perm_flag(flag):
                raise PermissionDenied(message)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def submit_required(view):
    """For pages that add or change data (Zugriff auf 'Einfügen')."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.can_submit:
            raise PermissionDenied("Du hast keine Berechtigung zum Einfügen von Daten.")
        return view(request, *args, **kwargs)

    return wrapper


def manager_required(view):
    """For member management: Admins und Rollen mit Verwaltungs-/Einladungsrechten."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.can_manage_members:
            raise PermissionDenied("Keine Berechtigung zur Mitgliederverwaltung.")
        return view(request, *args, **kwargs)

    return wrapper


def economy_required(view):
    """For production, stocks and transfers: no guests unless the site settings allow it."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.can_see_economy:
            raise PermissionDenied("Wirtschaftsdaten sind für Gäste nicht freigegeben.")
        return view(request, *args, **kwargs)

    return wrapper

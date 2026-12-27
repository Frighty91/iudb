from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse

# pages a member who is not let in for the active round may still open
OPEN_PATHS = ("round_waiting", "logout", "healthz", "metrics")


class RoundAccessMiddleware:
    """Members have to be let in for a new game round (user, 2026-12-27): until then they only see a waiting page.
    Their account and data stay."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not user.is_alliance_admin:
            try:
                name = resolve(request.path_info).url_name
            except Resolver404:
                name = None
            if name not in OPEN_PATHS:
                from .rounds import has_round_access

                if not has_round_access(user):
                    if request.headers.get("HX-Request"):
                        response = redirect("round_waiting")
                        response["HX-Redirect"] = reverse("round_waiting")
                        return response
                    return redirect("round_waiting")
        return self.get_response(request)

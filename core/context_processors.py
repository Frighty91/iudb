from django.db.utils import DatabaseError

from logistics.models import Offer, Order
from universe.models import Alliance

from .models import SiteSettings


def site(request):
    try:
        settings_obj = SiteSettings.load()
    except DatabaseError:  # e.g. before the first migration
        settings_obj = SiteSettings()

    open_offers_count = 0
    open_orders_count = 0
    war_count = 0
    if getattr(request, "user", None) and request.user.is_authenticated:
        try:
            open_offers_count = Offer.objects.filter(status=Offer.Status.OPEN).count()
            open_orders_count = Order.objects.filter(status=Order.Status.OPEN).count()
            # alliances at war: red badge on the menu item "Krieg" (user, 2026-12-25)
            war_count = Alliance.objects.filter(status="war").count()
        except DatabaseError:
            pass

    # Do not call it "site": Django's LoginView already uses that name.
    return {
        "alliance": settings_obj,
        "open_offers_count": open_offers_count,
        "open_orders_count": open_orders_count,
        "war_count": war_count,
    }

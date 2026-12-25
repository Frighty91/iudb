from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("", include("core.urls")),
    path("konto/", include("accounts.urls")),
    path("einfuegen/", include("ingest.urls")),
    path("sondierungen/", include("scans.urls")),
    path("techtree/", include("techtree.urls")),
    path("universum/", include("universe.urls")),
    path("bestellungen/", include("logistics.urls")),
    path("wirtschaft/", include("economy.urls")),
    path("genetik/", include("genetics.urls")),
    path("sitten/", include("sitting.urls")),
    path("spieler/", include("war.urls")),
    path("django-admin/", admin.site.urls),
]

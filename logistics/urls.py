from django.urls import path

from . import views

urlpatterns = [
    path("", views.order_list, name="order_list"),
    path("neu/", views.order_create, name="order_create"),
    path("ranking/", views.transfer_ranking, name="transfer_ranking"),
    path("ranking/auswertung/", views.ranking_settings, name="ranking_settings"),
    path("angebote/", views.offer_list, name="offer_list"),
    path("angebote/neu/", views.offer_create, name="offer_create"),
    path("angebote/<int:pk>/", views.offer_detail, name="offer_detail"),
    path("angebote/<int:pk>/bearbeiten/", views.offer_edit, name="offer_edit"),
    path("angebote/<int:pk>/annehmen/", views.offer_claim_create, name="offer_claim_create"),
    path("angebote/<int:pk>/abschliessen/", views.offer_close, name="offer_close"),
    path("angebote/<int:pk>/stornieren/", views.offer_cancel, name="offer_cancel"),
    path("angebote/<int:pk>/oeffnen/", views.offer_reopen, name="offer_reopen"),
    path("angebote/annahme/<int:pk>/loeschen/", views.offer_claim_delete, name="offer_claim_delete"),
    path("<int:pk>/", views.order_detail, name="order_detail"),
    path("<int:pk>/bearbeiten/", views.order_edit, name="order_edit"),
    path("<int:pk>/liefern/", views.delivery_create, name="delivery_create"),
    path("<int:pk>/erledigt/", views.order_close, name="order_close"),
    path("<int:pk>/stornieren/", views.order_cancel, name="order_cancel"),
    path("<int:pk>/serie-loeschen/", views.order_stop_series, name="order_stop_series"),
    path("<int:pk>/serie-beenden/", views.order_cancel_series, name="order_cancel_series"),
    path("<int:pk>/oeffnen/", views.order_reopen, name="order_reopen"),
    path("transfers/", views.transfer_list, name="transfer_list"),
    path("lesezeichen/", views.fleet_bookmarklet, name="fleet_bookmarklet"),
    path("lieferung/<int:pk>/loeschen/", views.delivery_delete, name="delivery_delete"),
]

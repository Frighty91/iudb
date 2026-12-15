from django.urls import path

from . import views

urlpatterns = [
    path("", views.order_list, name="order_list"),
    path("neu/", views.order_create, name="order_create"),
    path("ranking/", views.transfer_ranking, name="transfer_ranking"),
    path("<int:pk>/", views.order_detail, name="order_detail"),
    path("<int:pk>/bearbeiten/", views.order_edit, name="order_edit"),
    path("<int:pk>/liefern/", views.delivery_create, name="delivery_create"),
    path("<int:pk>/erledigt/", views.order_close, name="order_close"),
    path("<int:pk>/stornieren/", views.order_cancel, name="order_cancel"),
    path("<int:pk>/oeffnen/", views.order_reopen, name="order_reopen"),
    path("transfers/", views.transfer_list, name="transfer_list"),
    path("lieferung/<int:pk>/loeschen/", views.delivery_delete, name="delivery_delete"),
]

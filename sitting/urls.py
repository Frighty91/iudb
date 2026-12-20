from django.urls import path

from . import views

urlpatterns = [
    path("", views.sitting_list, name="sitting_list"),
    path("meine/", views.my_orders, name="sitting_mine"),
    path("historie/", views.history, name="sitting_history"),
    path("einstellungen/", views.sitter_settings, name="sitting_settings"),
    path("geholfen/", views.free_help, name="sitting_free_help"),
    path("<int:pk>/erledigt/", views.order_done, name="sitting_order_done"),
    path("<int:pk>/loeschen/", views.order_delete, name="sitting_order_delete"),
]

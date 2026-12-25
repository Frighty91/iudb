from django.urls import path

from . import views

urlpatterns = [
    path("", views.player_overview, name="player_overview"),
    path("statistiken/", views.war_statistics, name="war_statistics"),
    path("liste/<str:key>/", views.player_list_add, name="player_list_add"),
    path("liste/<str:key>/<int:pk>/entfernen/", views.player_list_remove, name="player_list_remove"),
    path("einstellungen/", views.war_settings, name="war_settings"),
]

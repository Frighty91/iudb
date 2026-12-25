from django.urls import path

from . import views

urlpatterns = [
    path("", views.player_overview, name="player_overview"),
    path("statistiken/", views.war_statistics, name="war_statistics"),
    path("feinde/", views.enemy_list, name="enemy_list"),
    path("feinde/<int:pk>/entfernen/", views.enemy_remove, name="enemy_remove"),
    path("einstellungen/", views.war_settings, name="war_settings"),
]

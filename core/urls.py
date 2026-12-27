from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("einstellungen/", views.site_settings, name="site_settings"),
    path("administration/runden/", views.rounds_admin, name="rounds_admin"),
    path("healthz", views.healthz, name="healthz"),
    path("metrics", views.metrics, name="metrics"),
]

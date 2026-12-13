from django.urls import path

from . import views

urlpatterns = [
    path("", views.scan_list, name="scan_list"),
    path("highscore/", views.highscore, name="scan_highscore"),
    path("export.csv", views.scan_csv, name="scan_csv"),
    path("planet/<int:galaxy>/<int:system>/<int:position>/", views.planet_detail, name="planet_detail"),
]

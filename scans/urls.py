from django.urls import path

from . import views

urlpatterns = [
    path("", views.scan_list, name="scan_list"),
    path("reservieren/<int:planet_id>/", views.scan_planet_reserve, name="scan_planet_reserve"),
    path("reservieren/<int:pk>/verlaengern/", views.scan_planet_extend, name="scan_planet_extend"),
    path("reservieren/<int:pk>/freigeben/", views.scan_planet_release, name="scan_planet_release"),
    path("offen/", views.open_scans, name="open_scans"),
    path("offen/toggle/<int:planet_id>/", views.open_scan_toggle, name="open_scan_toggle"),
    path("offen/renew/<int:planet_id>/", views.open_scan_renew, name="open_scan_renew"),
    path("offen/system/", views.open_scan_reserve_system, name="open_scan_reserve_system"),
    path("filter/speichern/", views.preset_save, name="scan_preset_save"),
    path("filter/<int:pk>/loeschen/", views.preset_delete, name="scan_preset_delete"),
    path("filter/<int:pk>/standard/", views.preset_default, name="scan_preset_default"),
    path("highscore/", views.highscore, name="scan_highscore"),
    path("export.csv", views.scan_csv, name="scan_csv"),
    path("planet/<int:galaxy>/<int:system>/<int:position>/", views.planet_detail, name="planet_detail"),
]

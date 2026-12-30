from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path("", views.tech_list, name="tech_list"),
    path("graph/", views.tech_graph, name="tech_graph"),
    path("graph.json", views.tech_graph_json, name="tech_graph_json"),
    path("planer/", views.planner, name="planner"),
    path("zielplaner/", views.start_planner, name="start_planner"),
    path("zielplaner-v2/", views.start_planner_v2, name="start_planner_v2"),
    path("zielplaner-flexibel/", views.start_planner_flex, name="start_planner_flex"),
    path("zielplaner/stand/", views.start_planner_state, name="start_planner_state"),
    path("zielplaner/ergebnis/", views.start_planner_result, name="start_planner_result"),
    path("zielplaner/planungen/", views.start_planner_plans, name="start_planner_plans"),
    path(
        "zielplaner/planungen/<int:plan_id>/loeschen/",
        views.start_planner_plan_delete,
        name="start_planner_plan_delete",
    ),
    path(
        "zielplaner/einstellungen/<int:state_id>/",
        views.start_planner_settings_from,
        name="start_planner_settings_from",
    ),
    path("zielplaner/kalender/", views.start_planner_calendar, name="start_planner_calendar"),
    path("zielplaner/kalender/neu/", views.start_planner_calendar_reset, name="start_planner_calendar_reset"),
    path("zielplaner/kalender/<str:token>.ics", views.start_planner_calendar_feed, name="start_planner_calendar_feed"),
    path("startplaner/", RedirectView.as_view(pattern_name="start_planner", permanent=True)),
    path("aenderungen/", views.tech_changes, name="tech_changes"),
    path("sichern/", views.tech_transfer, name="tech_transfer"),
    path("sichern/export.json", views.tech_export, name="tech_export"),
    path("mitglieder/", views.member_buildings, name="member_buildings"),
    path("<slug:slug>/", views.tech_detail, name="tech_detail"),
    path("<slug:slug>/vorhanden/", views.toggle_owned, name="tech_toggle_owned"),
]

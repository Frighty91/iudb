from django.urls import path

from . import views

urlpatterns = [
    path("", views.overview, name="economy_overview"),
    path("zuordnen/<int:pk>/", views.assign_status, name="economy_assign"),
    path("parserstaende/", views.parser_status, name="parser_status"),
]

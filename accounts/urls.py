from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path("anmelden/", auth_views.LoginView.as_view(template_name="accounts/login.html"), name="login"),
    path("abmelden/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "passwort/",
        auth_views.PasswordChangeView.as_view(
            template_name="accounts/password_change.html", success_url="/konto/profil/"
        ),
        name="password_change",
    ),
    path("profil/", views.profile, name="profile"),
    path("einladung/<str:token>/", views.register, name="register"),
    path("mitglieder/", views.member_list, name="member_list"),
    path("mitglieder/<int:pk>/", views.member_edit, name="member_edit"),
    path("mitglieder/<int:pk>/passwort-link/", views.member_password_link, name="member_password_link"),
    path("passwort-neu/<str:token>/", views.password_reset_link, name="password_reset_link"),
    path("einladungen/", views.invite_list, name="invite_list"),
    path("einladungen/<int:pk>/widerrufen/", views.invite_revoke, name="invite_revoke"),
    path("protokoll/", views.audit_log, name="audit_log"),
    # Administration & Untermenüs
    path("administration/", views.admin_index, name="admin_index"),
    path("administration/parserhistorie/", views.admin_parser_history, name="admin_parser_history"),
    path("administration/parserhistorie/neu-parsen/", views.admin_parser_reparse_all, name="admin_parser_reparse_all"),
    path("administration/parserhistorie/<int:pk>/loeschen/", views.admin_parser_delete, name="admin_parser_delete"),
    path("administration/rechte/", views.admin_roles, name="admin_roles"),
    path("administration/einstellungen/", views.admin_db_settings, name="admin_db_settings"),
    path("administration/platzhalter-1/", views.admin_placeholder1, name="admin_placeholder1"),
    # the former "Platzhalter 2" is the ranking evaluation in logistics
    path(
        "administration/platzhalter-2/",
        RedirectView.as_view(pattern_name="ranking_settings", permanent=False),
        name="admin_placeholder2",
    ),
]

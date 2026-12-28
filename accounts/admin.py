from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import AuditEvent, Invite, PasswordResetLink, Role, User


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ["name", "is_admin", "sort_order"]
    ordering = ["sort_order", "id"]


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ["username", "roles_display", "game_rank", "home_planet", "is_active", "last_login"]
    list_filter = ["roles", "game_rank", "is_active"]
    filter_horizontal = ["roles"]
    fieldsets = [
        (None, {"fields": ["username", "password"]}),
        ("Allianz", {"fields": ["roles", "game_rank", "home_planet", "notes"]}),
        ("Status", {"fields": ["is_active", "is_superuser", "last_login", "date_joined"]}),
    ]
    add_fieldsets = [(None, {"classes": ["wide"], "fields": ["username", "roles", "password1", "password2"]})]

    @admin.display(description="Rollen")
    def roles_display(self, obj):
        return ", ".join(r.name for r in obj.roles.all()) or "–"


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    list_display = ["note", "roles_display", "created_by", "created_at", "expires_at", "used_by", "revoked"]
    filter_horizontal = ["roles"]
    readonly_fields = ["token_hash", "created_by", "used_by", "used_at"]

    @admin.display(description="Rollen")
    def roles_display(self, obj):
        return ", ".join(r.name for r in obj.roles.all()) or "–"


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ["created_at", "user", "action", "message", "ip_address"]
    list_filter = ["action"]
    readonly_fields = [f.name for f in AuditEvent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(PasswordResetLink)
class PasswordResetLinkAdmin(admin.ModelAdmin):
    list_display = ["user", "created_by", "created_at", "expires_at", "used_at", "revoked"]
    readonly_fields = ["user", "created_by", "created_at", "expires_at", "used_at"]

    def has_add_permission(self, request):
        return False  # made from the member page, where the link is shown once

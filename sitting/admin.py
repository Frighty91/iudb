from django.contrib import admin

from .models import SitterEvent, SitterOrder, SitterSettings


@admin.register(SitterOrder)
class SitterOrderAdmin(admin.ModelAdmin):
    list_display = ["pk", "owner", "kind", "item", "planet", "due", "is_standing", "done_at", "done_by"]
    list_filter = ["kind", "is_standing"]
    search_fields = ["owner__username", "task"]


@admin.register(SitterEvent)
class SitterEventAdmin(admin.ModelAdmin):
    list_display = ["created_at", "sitter", "owner", "action", "order"]
    list_filter = ["action"]


@admin.register(SitterSettings)
class SitterSettingsAdmin(admin.ModelAdmin):
    list_display = ["user", "allow_sitting", "rules_accepted_at"]

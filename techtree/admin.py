from django.contrib import admin

from .models import Cost, Requirement, Resource, SavedPlan, TechItem, TechItemRevision


class CostInline(admin.TabularInline):
    model = Cost
    extra = 0


class RequirementInline(admin.TabularInline):
    model = Requirement
    fk_name = "item"
    extra = 0
    raw_id_fields = ["requires", "origin"]


@admin.register(TechItem)
class TechItemAdmin(admin.ModelAdmin):
    list_display = ["name", "kind", "category", "fp", "is_placeholder", "last_confirmed"]
    list_filter = ["kind", "is_placeholder", "category"]
    search_fields = ["name", "game_id"]
    prepopulated_fields = {"slug": ["name"]}
    inlines = [CostInline, RequirementInline]


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ["name", "key", "order"]
    list_editable = ["order"]


@admin.register(TechItemRevision)
class TechItemRevisionAdmin(admin.ModelAdmin):
    list_display = ["item", "created_at", "paste"]
    raw_id_fields = ["item", "paste"]


@admin.register(SavedPlan)
class SavedPlanAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "kind", "updated_at")
    list_filter = ("kind",)
    search_fields = ("title", "owner__username")

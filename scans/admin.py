from django.contrib import admin

from .models import FilterPreset, GeoScan, Planet


@admin.register(Planet)
class PlanetAdmin(admin.ModelAdmin):
    list_display = ["coords", "planet_type", "object_type", "updated_at"]
    list_filter = ["galaxy", "planet_type"]


@admin.register(GeoScan)
class GeoScanAdmin(admin.ModelAdmin):
    list_display = ["planet", "reported_at", "planet_type", "life_conditions", "submitted_by"]
    list_filter = ["planet_type", "has_moon"]
    raw_id_fields = ["planet", "paste"]


@admin.register(FilterPreset)
class FilterPresetAdmin(admin.ModelAdmin):
    list_display = ["name", "user", "is_default", "query"]
    list_filter = ["is_default"]

from django.contrib import admin

from .models import Delivery, Order, OrderLine, TreasuryEntry


class OrderLineInline(admin.TabularInline):
    model = OrderLine
    extra = 0


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["pk", "requester", "coords", "purpose", "priority", "status", "created_at"]
    list_filter = ["status", "priority"]
    search_fields = ["requester__username", "purpose"]
    inlines = [OrderLineInline]


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = ["line", "supplier", "quantity", "created_at"]
    search_fields = ["supplier__username"]


@admin.register(TreasuryEntry)
class TreasuryEntryAdmin(admin.ModelAdmin):
    list_display = ["booked_at", "kind", "actor_name", "recipient_name", "amount", "balance"]
    list_filter = ["kind"]
    search_fields = ["actor_name", "recipient_name"]

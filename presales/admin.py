from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import EquipCapa, PreSpec, SiteCapa, StandardSpec


@admin.register(PreSpec)
class PreSpecAdmin(SimpleHistoryAdmin):
    list_display = ('no', 'title', 'line_code', 'site', 'product', 'status', 'updated_at')
    search_fields = ('no', 'title', 'line_code', 'product')


@admin.register(StandardSpec)
class StandardSpecAdmin(SimpleHistoryAdmin):
    list_display = ('product', 'name', 'version', 'status', 'updated_at')
    search_fields = ('product', 'name')


@admin.register(SiteCapa)
class SiteCapaAdmin(SimpleHistoryAdmin):
    list_display = ('site', 'building', 'free_u', 'free_power_w', 'free_ports', 'checked_on')


@admin.register(EquipCapa)
class EquipCapaAdmin(SimpleHistoryAdmin):
    list_display = ('title', 'line_code', 'site', 'product', 'updated_at')
    search_fields = ('title', 'line_code', 'product')

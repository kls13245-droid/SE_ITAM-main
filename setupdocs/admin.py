from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import HostnameChange, SetupDoc, SetupGuest, SetupUnit


@admin.register(SetupDoc)
class SetupDocAdmin(SimpleHistoryAdmin):
    list_display = ('title', 'source', 'pjt_code', 'product', 'status', 'updated_at')
    search_fields = ('title', 'pjt_code')


@admin.register(SetupUnit)
class SetupUnitAdmin(SimpleHistoryAdmin):
    list_display = ('hostname', 'kind', 'serial_number', 'doc', 'locked')
    search_fields = ('hostname', 'serial_number')


admin.site.register(SetupGuest)
admin.site.register(HostnameChange)

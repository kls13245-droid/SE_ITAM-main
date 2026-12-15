from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import IntakeFile, IntakeMac, IntakeRack, IntakeServer


@admin.register(IntakeRack)
class IntakeRackAdmin(SimpleHistoryAdmin):
    list_display = ('name', 'purpose', 'pjt_code', 'location', 'total_u')
    search_fields = ('name', 'purpose', 'pjt_code')


@admin.register(IntakeServer)
class IntakeServerAdmin(SimpleHistoryAdmin):
    list_display = ('hostname', 'model_name', 'serial_number', 'rack', 'start_u')
    search_fields = ('hostname', 'serial_number', 'model_name')


admin.site.register(IntakeMac)
admin.site.register(IntakeFile)

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import CorpAsset, CorpEvent, CorpLocation, CorpPM, CorpRack, CorpVendor


@admin.register(CorpAsset)
class CorpAssetAdmin(SimpleHistoryAdmin):
    list_display = ('mgmt_no', 'serial_number', 'kind', 'model_name', 'status', 'location', 'team', 'manager_main')
    list_filter = ('status', 'kind', 'team')
    search_fields = ('mgmt_no', 'serial_number', 'model_name', 'hostname', 'user_name')


admin.site.register(CorpLocation, SimpleHistoryAdmin)
admin.site.register(CorpRack, SimpleHistoryAdmin)
admin.site.register(CorpEvent)
admin.site.register(CorpPM)
admin.site.register(CorpVendor, SimpleHistoryAdmin)

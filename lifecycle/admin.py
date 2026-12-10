from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import License, LicenseAllocation, LicenseKeyAccess, LicensePeriod, WarrantyPeriod


class PeriodInline(admin.TabularInline):
    model = LicensePeriod
    extra = 0


class AllocationInline(admin.TabularInline):
    model = LicenseAllocation
    extra = 0


@admin.register(License)
class LicenseAdmin(SimpleHistoryAdmin):
    list_display = ('product_name', 'name', 'kind', 'quantity', 'basis', 'pjt', 'retired')
    list_filter = ('kind', 'retired')
    search_fields = ('product_name', 'name', 'customer')
    inlines = [PeriodInline, AllocationInline]  # 키는 관리자 화면에 보이지 않게 둔다 (열람 기록을 남기지 못하므로)


@admin.register(WarrantyPeriod)
class WarrantyAdmin(SimpleHistoryAdmin):
    list_display = ('serial_number', 'hostname', 'model_name', 'start', 'end', 'reason')
    search_fields = ('serial_number', 'hostname', 'model_name')


@admin.register(LicenseKeyAccess)
class KeyAccessAdmin(admin.ModelAdmin):
    list_display = ('at', 'action', 'user', 'key_label')
    readonly_fields = [f.name for f in LicenseKeyAccess._meta.fields]

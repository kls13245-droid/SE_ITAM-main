from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import (CpuSpec, DirectPrice, MasterList, ModelLifecycle, ModelSpecLink, PartCode, ServerSlotSpec, SpecSnapshot,
                     ValueAlias)


@admin.register(PartCode)
class PartCodeAdmin(SimpleHistoryAdmin):
    list_display = ('name', 'cis_code', 'key', 'updated_at')
    search_fields = ('name', 'cis_code', 'key')


@admin.register(MasterList)
class MasterListAdmin(SimpleHistoryAdmin):
    list_display = ('name', 'group', 'source', 'updated_at')
    list_filter = ('group',)
    search_fields = ('name',)


@admin.register(ValueAlias)
class ValueAliasAdmin(SimpleHistoryAdmin):
    list_display = ('list_name', 'alias', 'value', 'updated_at')
    search_fields = ('list_name', 'alias', 'value')


@admin.register(CpuSpec)
class CpuSpecAdmin(SimpleHistoryAdmin):
    list_display = ('name', 'clock', 'cores')
    search_fields = ('name',)


@admin.register(ServerSlotSpec)
class ServerSlotSpecAdmin(SimpleHistoryAdmin):
    list_display = ('model', 'maker', 'status', 'updated_at')
    list_filter = ('maker', 'status')
    search_fields = ('model',)


@admin.register(ModelSpecLink)
class ModelSpecLinkAdmin(SimpleHistoryAdmin):
    list_display = ('group', 'maker', 'model', 'spec', 'status', 'checked_on', 'updated_at')
    list_filter = ('group', 'maker', 'status')
    search_fields = ('model', 'spec')


@admin.register(ModelLifecycle)
class ModelLifecycleAdmin(SimpleHistoryAdmin):
    list_display = ('category', 'maker', 'model', 'eol_date', 'eosl_date', 'announce', 'successor')
    list_filter = ('category', 'announce')
    search_fields = ('maker', 'model')


@admin.register(DirectPrice)
class DirectPriceAdmin(SimpleHistoryAdmin):
    list_display = ('key', 'unit_price', 'unit_note', 'base_date', 'updated_at')


@admin.register(SpecSnapshot)
class SpecSnapshotAdmin(admin.ModelAdmin):
    """SPEC 결과 파일 (넣기는 python3 manage.py load_spec_results)"""
    list_display = ('suite', 'file_name', 'downloaded_on', 'row_count', 'is_active', 'imported_at')
    list_filter = ('suite', 'is_active')
    readonly_fields = ('suite', 'file_name', 'downloaded_on', 'row_count', 'imported_at')

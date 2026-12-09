from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import CheckLine, CheckRound, Project, ReceivingUnit, SourceDoc, SourceItem


class SourceItemInline(admin.TabularInline):
    model = SourceItem
    extra = 0
    fields = ('order', 'block', 'maker', 'model', 'part_no', 'qty', 'serial_number')


@admin.register(Project)
class ProjectAdmin(SimpleHistoryAdmin):
    list_display = ('project_code', 'pjt', 'name', 'case', 'customer', 'status', 'updated_at')
    search_fields = ('project_code', 'name', 'customer')
    list_filter = ('status', ('pjt', admin.EmptyFieldListFilter))
    raw_id_fields = ('pjt',)


@admin.register(SourceDoc)
class SourceDocAdmin(SimpleHistoryAdmin):
    list_display = ('project', 'kind', 'doc_no', 'vendor', 'received_on', 'created_at')
    list_filter = ('kind',)
    inlines = [SourceItemInline]


class CheckLineInline(admin.TabularInline):
    model = CheckLine
    extra = 0
    fields = ('order', 'level', 'field', 'base_value', 'target_value', 'result', 'reason')
    readonly_fields = ('order', 'level', 'field', 'base_value', 'target_value', 'result')


@admin.register(CheckRound)
class CheckRoundAdmin(SimpleHistoryAdmin):
    list_display = ('project', 'base_doc', 'target_doc', 'status', 'confirmed_by', 'created_at')
    list_filter = ('status',)
    inlines = [CheckLineInline]


@admin.register(ReceivingUnit)
class ReceivingUnitAdmin(SimpleHistoryAdmin):
    list_display = ('project', 'model', 'seq', 'serial_number', 'hostname', 'stage')
    search_fields = ('serial_number', 'hostname', 'model')
    list_filter = ('stage', 'block')

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import PptTemplate, ReviewCase, ReviewDiagram, ReviewOutput, SpecItem
from catalog.models import CpuSpec, MasterList, ModelSpecLink, PartCode, ServerSlotSpec, ValueAlias


class ReviewOutputInline(admin.TabularInline):
    model = ReviewOutput
    extra = 0
    fields = ('created_at', 'created_by', 'ok', 'pptx', 'xlsx')
    readonly_fields = fields


class SpecItemInline(admin.TabularInline):
    model = SpecItem
    extra = 0
    fields = ('order', 'block', 'origin', 'kind', 'name', 'maker', 'model', 'qty', 'note')


@admin.register(ReviewCase)
class ReviewCaseAdmin(SimpleHistoryAdmin):
    list_display = ('title', 'line', 'product', 'year', 'status', 'input_mode', 'source_name', 'updated_at')
    list_filter = ('status', 'year', 'input_mode')
    search_fields = ('title', 'line', 'product')
    inlines = [SpecItemInline, ReviewOutputInline]


@admin.register(ReviewDiagram)
class ReviewDiagramAdmin(SimpleHistoryAdmin):
    list_display = ('case', 'kind', 'updated_by', 'updated_at')
    list_filter = ('kind',)


@admin.register(PptTemplate)
class PptTemplateAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'uploaded_by', 'uploaded_at')

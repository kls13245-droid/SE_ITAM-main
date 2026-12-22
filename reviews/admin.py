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
    list_display = ('title', 'kind', 'line', 'product', 'year', 'status', 'input_mode', 'source_name', 'updated_at')
    list_filter = ('kind', 'status', 'year', 'input_mode')
    search_fields = ('title', 'line', 'product')
    inlines = [SpecItemInline, ReviewOutputInline]


@admin.register(ReviewDiagram)
class ReviewDiagramAdmin(SimpleHistoryAdmin):
    list_display = ('case', 'kind', 'updated_by', 'updated_at')
    list_filter = ('kind',)


@admin.register(PptTemplate)
class PptTemplateAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'uploaded_by', 'uploaded_at')


# 견적 (2026-12-11)
from .models import Quote, QuoteGroup, QuoteLine, QuoteRound  # noqa: E402


@admin.register(QuoteRound)
class QuoteRoundAdmin(SimpleHistoryAdmin):
    list_display = ('case', 'no', 'stage', 'created_at')
    list_filter = ('stage',)


@admin.register(Quote)
class QuoteAdmin(SimpleHistoryAdmin):
    list_display = ('round', 'vendor', 'sheet', 'quote_date', 'total_supply', 'adopted')
    list_filter = ('vendor', 'adopted')


@admin.register(QuoteLine)
class QuoteLineAdmin(admin.ModelAdmin):
    """부품별 가격 추이를 뽑을 때 쓰는 목록 (부품 열쇠·업체·견적일로 거름)"""
    list_display = ('part_key', 'category', 'desc', 'qty', 'unit_part_price', 'quote')
    list_filter = ('category', 'quote__vendor', 'quote__quote_date')
    search_fields = ('part_key', 'desc', 'part_no')


admin.site.register(QuoteGroup)
from .models import ReviewCasePjt  # noqa: E402
admin.site.register(ReviewCasePjt)

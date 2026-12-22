from django.contrib import admin

from .models import CodeName, CustomerCode, MondaySync, PjtCode, ProductVersion, SiteOffice


@admin.register(PjtCode)
class PjtCodeAdmin(admin.ModelAdmin):
    """monday가 원본이라 관리자 화면에서도 보기만 한다 (가져오기는 화면의 기준정보 → PJT 코드)."""
    list_display = ('code', 'sales_year', 'customer', 'line', 'product', 'version', 'suffix',
                    'code_type', 'monday_status', 'monday_group', 'is_active', 'synced_at')
    list_filter = ('is_active', 'code_type', 'sales_year', 'customer')
    search_fields = ('code', 'raw_name', 'monday_item_id')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(CustomerCode)
class CustomerCodeAdmin(admin.ModelAdmin):
    """monday가 원본이라 보기만 한다."""
    list_display = ('code', 'customer', 'line', 'site', 'customer_group', 'is_active', 'synced_at')
    list_filter = ('is_active', 'site', 'customer')
    search_fields = ('code', 'raw_name', 'monday_item_id')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(SiteOffice)
class SiteOfficeAdmin(admin.ModelAdmin):
    """monday가 원본이라 보기만 한다."""
    list_display = ('code', 'site', 'description', 'is_active', 'synced_at')
    list_filter = ('is_active', 'site')
    search_fields = ('code', 'site', 'description')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ProductVersion)
class ProductVersionAdmin(admin.ModelAdmin):
    """monday가 원본이라 보기만 한다."""
    list_display = ('code', 'product', 'version', 'name', 'family', 'status', 'base_version', 'is_active', 'synced_at')
    list_filter = ('is_active', 'family', 'status')
    search_fields = ('code', 'name', 'description')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(MondaySync)
class MondaySyncAdmin(admin.ModelAdmin):
    list_display = ('started_at', 'kind', 'started_by', 'ok', 'total', 'created', 'updated', 'deactivated', 'with_issues')
    list_filter = ('kind', 'ok')
    readonly_fields = [f.name for f in MondaySync._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(CodeName)
class CodeNameAdmin(admin.ModelAdmin):
    """사업장·라인 우리말 이름. 고친 이름을 기존 건에 넣으려면 서버에서 manage.py fill_case_lines --apply"""
    list_display = ('code', 'name', 'updated_at')
    list_editable = ('name',)
    search_fields = ('code', 'name')

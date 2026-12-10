from django.urls import path

from . import views

urlpatterns = [
    path('api/lifecycle/options/', views.options, name='lc_options'),
    path('api/lifecycle/models/', views.models_, name='lc_models'),
    path('api/lifecycle/models/<int:pk>/', views.model_detail, name='lc_model'),
    path('api/lifecycle/models/<int:pk>/history/', views.model_history, name='lc_model_history'),
    path('api/lifecycle/models/<int:pk>/devices/', views.model_devices, name='lc_model_devices'),
    path('api/lifecycle/licenses/', views.licenses, name='lc_licenses'),
    path('api/lifecycle/licenses/<int:pk>/', views.license_detail, name='lc_license'),
    path('api/lifecycle/licenses/<int:pk>/periods/', views.license_periods, name='lc_license_periods'),
    path('api/lifecycle/licenses/<int:pk>/allocations/', views.license_allocations, name='lc_license_allocations'),
    path('api/lifecycle/licenses/<int:pk>/keys/', views.license_keys, name='lc_license_keys'),
    path('api/lifecycle/licenses/<int:pk>/key-log/', views.key_log, name='lc_key_log'),
    path('api/lifecycle/periods/<int:pk>/', views.period_detail, name='lc_period'),
    path('api/lifecycle/allocations/<int:pk>/', views.allocation_detail, name='lc_allocation'),
    path('api/lifecycle/keys/<int:pk>/', views.key_detail, name='lc_key'),
    path('api/lifecycle/keys/<int:pk>/reveal/', views.key_reveal, name='lc_key_reveal'),
    path('api/lifecycle/warranties/', views.warranties, name='lc_warranties'),
    path('api/lifecycle/warranties/<int:pk>/', views.warranty_detail, name='lc_warranty'),
    path('api/lifecycle/expiries/', views.expiry_list, name='lc_expiries'),
    path('api/lifecycle/import/field-warranty/', views.import_field_warranty, name='lc_import_field_warranty'),
    path('api/lifecycle/import/<str:kind>/', views.import_file, name='lc_import'),
]

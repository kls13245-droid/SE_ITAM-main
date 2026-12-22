from django.urls import path

from . import views

urlpatterns = [
    path('api/search/', views.global_search, name='global_search'),
    path('api/core/pjt-codes/', views.pjt_codes, name='pjt_codes'),
    path('api/core/pjt-codes/search/', views.pjt_search, name='pjt_search'),
    path('api/core/pjt-codes/sync/', views.pjt_codes_sync, name='pjt_codes_sync'),
    path('api/core/customer-codes/', views.customer_codes, name='customer_codes'),
    path('api/core/site-offices/', views.site_offices, name='site_offices'),
    path('api/core/products/', views.products, name='products'),
    path('api/core/import/<str:kind>/', views.import_codes, name='core_import'),
    path('api/core/import/<str:kind>/template/', views.import_template, name='core_import_template'),
]

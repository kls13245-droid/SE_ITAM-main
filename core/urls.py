from django.urls import path

from . import views

urlpatterns = [
    path('api/core/pjt-codes/', views.pjt_codes, name='pjt_codes'),
    path('api/core/pjt-codes/sync/', views.pjt_codes_sync, name='pjt_codes_sync'),
    path('api/core/customer-codes/', views.customer_codes, name='customer_codes'),
]

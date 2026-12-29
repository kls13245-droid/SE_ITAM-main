from django.urls import path

from . import views

urlpatterns = [
    path('api/presales/meta/', views.meta, name='presales_meta'),
    path('api/presales/calibration/', views.calibration, name='presales_calibration'),
    path('api/presales/standards/', views.standards, name='presales_standards'),
    path('api/presales/standards/<int:std_id>/', views.standard, name='presales_standard'),
    path('api/presales/capa/', views.capa, name='presales_capa'),
    path('api/presales/equip-capa/', views.equip_capas, name='presales_equip_capas'),
    path('api/presales/equip-capa/<int:eq_id>/', views.equip_capa, name='presales_equip_capa'),
    path('api/presales/', views.prespecs, name='presales'),
    path('api/presales/<int:ps_id>/', views.prespec, name='presales_detail'),
    path('api/presales/<int:ps_id>/estimate/', views.recalc, name='presales_estimate'),
    path('api/presales/<int:ps_id>/confirm/', views.confirm, name='presales_confirm'),
    path('api/presales/<int:ps_id>/hand-over/', views.hand_over, name='presales_hand_over'),
    path('api/presales/<int:ps_id>/excel/', views.excel, name='presales_excel'),
]

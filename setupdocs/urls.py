from django.urls import path

from . import views

urlpatterns = [
    path('api/setup-docs/', views.docs, name='setup_docs'),
    path('api/setup-docs/sources/', views.sources, name='setup_doc_sources'),
    path('api/setup-docs/<int:doc_id>/', views.doc_detail, name='setup_doc'),
    path('api/setup-docs/<int:doc_id>/units/', views.add_unit, name='setup_doc_add_unit'),
    path('api/setup-docs/<int:doc_id>/hand-over/', views.hand_over, name='setup_doc_hand_over'),
    path('api/setup-docs/<int:doc_id>/excel/', views.excel, name='setup_doc_excel'),
    path('api/setup-docs/<int:doc_id>/rack/', views.rack, name='setup_doc_rack'),
    path('api/setup-docs/units/<int:unit_id>/', views.unit_detail, name='setup_doc_unit'),
    path('api/setup-docs/<int:doc_id>/refill-vms/', views.refill_vms, name='setup_doc_refill_vms'),
    path('api/setup-docs/guests/<int:guest_id>/move/', views.move_guest, name='setup_doc_move_guest'),
    path('api/setup-docs/units/<int:unit_id>/sn/', views.unit_sn, name='setup_doc_unit_sn'),
]

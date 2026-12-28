from django.urls import path

from . import views

urlpatterns = [
    path('api/receiving/projects/', views.projects, name='receiving_projects'),
    path('api/receiving/pjt-choices/', views.pjt_choices, name='receiving_pjt_choices'),
    path('api/receiving/projects/<str:code>/', views.project_detail, name='receiving_project'),
    path('api/receiving/projects/<str:code>/po/', views.make_po, name='receiving_make_po'),
    path('api/receiving/projects/<str:code>/docs/', views.add_doc, name='receiving_add_doc'),
    path('api/receiving/projects/<str:code>/compare/', views.compare, name='receiving_compare'),
    path('api/receiving/projects/<str:code>/delivery/parse/', views.parse_delivery, name='receiving_parse_delivery'),
    path('api/receiving/docs/<int:doc_id>/', views.delete_doc, name='receiving_doc'),
    path('api/receiving/delete-check/<str:kind>/<str:key>/', views.delete_check, name='receiving_delete_check'),
    path('api/receiving/docs/<int:doc_id>/file/', views.attach_doc_file, name='receiving_doc_file'),
    path('api/receiving/rounds/<int:round_id>/', views.round_detail, name='receiving_round'),
    path('api/receiving/rounds/<int:round_id>/confirm/', views.confirm_round, name='receiving_confirm'),
    path('api/receiving/rounds/<int:round_id>/reopen/', views.reopen_round, name='receiving_reopen'),
    path('api/receiving/lines/<int:line_id>/', views.line_reason, name='receiving_line'),
    path('api/receiving/units/<int:unit_id>/', views.update_unit, name='receiving_unit'),
    path('api/receiving/projects/<str:code>/place/', views.place_units, name='receiving_place_units'),
    path('api/racks/<int:rack_id>/delivery-docs/', views.rack_delivery_docs, name='rack_delivery_docs'),
    path('api/receiving/files/<str:kind>/<int:obj_id>/', views.delivery_file, name='receiving_delivery_file'),
    path('api/receiving/attachments/<int:att_id>/', views.delete_attachment, name='receiving_attachment'),
]

from django.urls import path

from . import views

urlpatterns = [
    path('api/intake/', views.overview, name='intake'),
    path('api/intake/racks/', views.racks, name='intake_racks'),
    path('api/intake/racks/<int:rack_id>/', views.rack_detail, name='intake_rack'),
    path('api/intake/racks/<int:rack_id>/servers/', views.add_server, name='intake_add_server'),
    path('api/intake/racks/<int:rack_id>/macs/paste/', views.mac_paste, name='intake_mac_paste'),
    path('api/intake/racks/<int:rack_id>/parts/', views.parts, name='intake_parts'),
    path('api/intake/racks/<int:rack_id>/receiving/', views.receiving, name='intake_receiving'),
    path('api/intake/racks/<int:rack_id>/transfer/', views.transfer, name='intake_transfer'),
    path('api/intake/servers/<int:server_id>/', views.server_detail, name='intake_server'),
    path('api/intake/servers/<int:server_id>/macs/', views.server_macs, name='intake_server_macs'),
    path('api/intake/servers/<int:server_id>/memory/', views.server_memory, name='intake_server_memory'),
    path('api/intake/files/', views.files, name='intake_files'),
    path('api/intake/files/<int:file_id>/', views.file_detail, name='intake_file'),
    path('api/intake/files/<int:file_id>/preview/', views.file_preview, name='intake_file_preview'),
    path('api/intake/racks/<int:rack_id>/setup/', views.setup_import, name='intake_setup_import'),
    path('api/intake/receiving-docs/<int:doc_id>/file/', views.receiving_doc_file, name='intake_receiving_doc'),
]

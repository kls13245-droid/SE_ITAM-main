from django.urls import path

from . import views

urlpatterns = [
    path('api/corpit/', views.overview, name='corpit'),
    path('api/corpit/assets/', views.assets, name='corpit_assets'),
    path('api/corpit/assets/<int:asset_id>/', views.asset_detail, name='corpit_asset'),
    path('api/corpit/assets/<int:asset_id>/events/', views.events, name='corpit_events'),
    path('api/corpit/assets/<int:asset_id>/pm/', views.pms, name='corpit_pms'),
    path('api/corpit/pm/due/', views.pm_due, name='corpit_pm_due'),
    path('api/corpit/events/', views.event_log, name='corpit_event_log'),
    path('api/corpit/locations/', views.locations, name='corpit_locations'),
    path('api/corpit/locations/<int:loc_id>/', views.location_detail, name='corpit_location'),
    path('api/corpit/racks/', views.racks, name='corpit_racks'),
    path('api/corpit/racks/<int:rack_id>/', views.rack_detail, name='corpit_rack'),
    path('api/corpit/import/', views.import_excel, name='corpit_import'),
    path('api/corpit/import/template/', views.import_template, name='corpit_import_template'),
    path('api/corpit/home/', views.home, name='corpit_home'),
    path('api/corpit/vendors/', views.vendors, name='corpit_vendors'),
    path('api/corpit/vendors/<int:vendor_id>/', views.vendor_detail, name='corpit_vendor'),
    path('api/corpit/vendors/<int:vendor_id>/move/', views.vendor_move, name='corpit_vendor_move'),
    path('api/corpit/from-intake/<int:server_id>/', views.from_intake, name='corpit_from_intake'),
]

from django.urls import path

from . import views

urlpatterns = [
    path('api/workboard/', views.board, name='workboard'),
]

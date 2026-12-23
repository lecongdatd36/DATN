from django.urls import path
from . import bank_transfer_views as views

app_name = 'bank_transfer'
urlpatterns = [
    path('create/<int:order_id>/', views.create, name='create'),
    path('deposit/<uuid:token>/', views.deposit_create, name='deposit_create'),
    path('result/<uuid:token>/', views.result, name='result'),
    path('state/<uuid:token>/', views.state, name='state'),
    path('webhook/', views.webhook, name='webhook'),
]

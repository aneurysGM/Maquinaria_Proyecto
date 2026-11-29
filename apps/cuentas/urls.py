from django.urls import path
from django.contrib.auth.views import LogoutView
from . import views


app_name = "cuentas"

urlpatterns = [
    path('login/', views.IniciarSesionView.as_view(), name='login'),
    path('recuperar-contrasena/', views.SolicitarRecuperacionView.as_view(), name='recuperar_contrasena'),
    path('recuperar-contrasena/verificar/', views.VerificarRecuperacionView.as_view(), name='verificar_recuperacion'),
    path('recuperar-contrasena/nueva/', views.NuevaContrasenaRecuperacionView.as_view(), name='nueva_contrasena'),
    path('logout/', LogoutView.as_view(next_page='index'), name='logout'),
    path('registro/', views.RegistrarClienteView.as_view(), name='registro'),
    path('dashboard/', views.DashboardAdminView.as_view(), name='dashboard'),
]
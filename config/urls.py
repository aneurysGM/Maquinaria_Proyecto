"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from apps.inventario.views import CatalogoPublicoView, InicioPublicoView
from django.contrib.auth import views as auth_views

from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', InicioPublicoView.as_view(), name='index'),
    path('catalogo/', CatalogoPublicoView.as_view(), name='catalogo'),
    path('ventas/cierres-mensuales/', include('apps.cierre_mensual.urls')),
    path('ventas/', include('apps.ventas.urls')),
    # Rutas de la app cuentas (prefijo /cuentas/ o directamente en la raíz)
    path('auth/', include('apps.cuentas.urls')),
    path('inventario/', include('apps.inventario.urls')),
    path('marcas/', include('apps.marca.urls')),
    path('alquileres/', include('apps.alquileres.urls')),
    path('mantenimiento/ordenes/', include('apps.ordenes_trabajo.urls')),
    path('mantenimiento/repuestos/', include('apps.Repuestos_Inventario.urls')),
    path('mantenimiento/', include('apps.mantenimiento.urls')),
    path('tecnicos/', include('apps.tecnico_mantenimiento.urls')),
    path('configuraciones/', include('apps.configuraciones.urls')),
    path('reportes/', include('apps.reportes.urls')),
    path('clientes/', include('apps.clientes.urls')),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    
    urlpatterns += [
        path('admin/', admin.site.urls),
        path('reset-password/', auth_views.PasswordResetView.as_view(), name='password_reset'),
        path('reset-password/send/', auth_views.PasswordResetDoneView.as_view(), name='password_reset_done'),   
        path('reset-password/confirm/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(), name='password_reset_confirm'),
        path('reset-password/complete/', auth_views.PasswordResetCompleteView.as_view(), name='password_reset_complete'),
    ]
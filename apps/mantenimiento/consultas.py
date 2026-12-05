from .models import Mantenimiento


def mantenimientos_abiertos():
    """Devuelve mantenimientos sin finalizar, tanto actuales como futuros."""
    return Mantenimiento.objects.filter(fecha_fin__isnull=True).select_related(
        'unidad__maquinaria', 'tecnico',
    ).order_by('fecha', 'pk')

"""Permisos de acceso a reportes."""

def puede_ver_reportes(usuario):
    """Permite consultar reportes a administradores activos y autenticados."""
    return bool(
        usuario.is_authenticated
        and usuario.is_active
        and (usuario.is_superuser or usuario.es_administrador)
    )

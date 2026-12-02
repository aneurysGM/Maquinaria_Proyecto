# Configuraciones → Datos de soporte

El Administrador dispone de **Datos de soporte** junto a **Mi perfil**, en
Configuraciones. Puede editar teléfono, WhatsApp, correo y horario de atención
en `/configuraciones/datos-soporte/`. **Guardar datos** persiste los cuatro
campos y muestra una confirmación. **Ver soporte público** abre `/#soporte`.

La migración `configuraciones.0001_initial` crea un único registro con los
valores que ya mostraba la página:

- Teléfono y WhatsApp: `(809) 000-0000`.
- Correo: `soporte@maquirent.com`.
- Horario: `Lunes a sábado, 7:00 a. m. – 6:00 p. m.`.

La página pública consulta la base de datos en cada petición. Conserva sus
tarjetas, iconos, estilos y preguntas frecuentes; los textos largos pueden
ajustarse al ancho disponible. Los enlaces se calculan desde los datos guardados:
`tel:`, `https://wa.me/` y `mailto:`. Los números dominicanos de diez dígitos
reciben el prefijo `1`; los internacionales con `+` conservan su código de país.
Los espacios, guiones y paréntesis se conservan al mostrar el número y se
eliminan del enlace. Los caracteres reservados del correo se codifican en la URL.

Los cuatro campos son obligatorios. El servidor valida el formato del correo,
los números y las longitudes; un error conserva los valores introducidos y no
guarda cambios parciales. El texto público se escapa mediante las plantillas de
Django. La base de datos impide crear otro registro de soporte.

## Permisos

La tarjeta solo se muestra al Administrador. El servidor comprueba el permiso
antes de consultar o modificar el registro, tanto en GET como en POST. Cliente,
Técnico y Tercero reciben HTTP 403 al usar directamente la URL; `is_staff` no les
otorga acceso. Se conserva la regla del sistema que considera Administrador al
superusuario. Una sesión anónima o inactiva debe autenticarse. El formulario
mantiene la protección CSRF y solo permite guardar los cuatro campos declarados.

## Instalación

```powershell
.\.venv\Scripts\python.exe manage.py migrate
```

La migración se aplicó en la base local. El respaldo previo está en
`test/evidencias/soporte/antes_datos_soporte.sqlite3`, fuera de Git. Las pruebas
de edición usan exclusivamente la base temporal de Django; la base local queda
con los datos iniciales publicados. Se compararon las 35 tablas anteriores de
datos con el respaldo y se conservaron sin cambios; solo se agregó la tabla de
soporte y los metadatos de migración, tipo de contenido y permisos de Django.

## Verificación del 29 de noviembre de 2026

Pasaron **20 pruebas nuevas de soporte** y **38 pruebas de regresión** de
Configuraciones, Mi perfil e Inventario:

```powershell
.\.venv\Scripts\python.exe manage.py test apps.configuraciones apps.inventario test.django.configuraciones.tests_soporte test.django.configuraciones.tests_perfil test.django.configuraciones.tests --noinput
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

Se comprobaron los valores iniciales, la precarga del formulario, el guardado y
la lectura posterior desde otro cliente anónimo, los textos y los tres enlaces
públicos, los números internacionales, las preguntas frecuentes, el guardado
repetido sin duplicados, el rechazo de datos inválidos, CSRF, el escape de HTML y
los permisos de cada rol mediante GET y POST directos. También se comprobó que
repetir la carga inicial no sobrescribe los datos editados y que los campos
adicionales del POST no cambian cuentas ni permisos.
La sección Soporte renderizada con los valores iniciales es idéntica al HTML
anterior, incluidas todas las preguntas frecuentes.

Al incluir todas las pruebas históricas de Configuraciones apareció un error
previo en `tests_merge_49758d3`: su prueba de cierre mensual intenta registrar
un pago que supera el saldo de un concepto. Se reprodujo el mismo
`ValidationError` en un worktree limpio del commit anterior `cdf8aca`, antes de
estos cambios. Ese comportamiento de pagos queda fuera de este cambio.

Las pruebas de desarrollo permanecen en
`test/django/configuraciones/tests_soporte.py`, dentro de la carpeta local
`test/` excluida de Git por la política existente del repositorio.

Comprobación manual reproducible:

1. Entrar como Administrador, abrir Configuraciones → Datos de soporte y guardar
   los cuatro campos. Abrir `/#soporte` y comprobar textos y destinos de los enlaces.
2. Recargar el formulario y la página pública para verificar la persistencia.
3. Entrar como Cliente y como Técnico: comprobar que no aparece la tarjeta e
   intentar GET y POST a `/configuraciones/datos-soporte/`; deben responder 403
   y conservar el registro.
4. Probar campos vacíos, un correo inválido y un número con letras; deben mostrar
   errores sin modificar los valores públicos.

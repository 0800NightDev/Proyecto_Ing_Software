# Sistema de Reservas para Barbería

Aplicación web para gestionar citas, pagos manuales y administración operativa de una barbería.

## Funcionalidades principales

- Reserva de citas por servicio, empleado, fecha y hora.
- Validación de disponibilidad en tiempo real.
- Flujo de pago manual con comprobante y estado `pending_payment`.
- Panel administrativo para:
  - gestionar empleados,
  - gestionar servicios (nombre, duración, precio),
  - aprobar/rechazar pagos,
  - actualizar estado de citas,
  - visualizar calendario y métricas.
- Envío de correos de confirmación y recordatorio.
- Tema claro/oscuro en interfaz.

## Tecnologías

- Backend: Python + Flask
- ORM y base de datos: SQLAlchemy + SQLite
- Scheduler: APScheduler
- Seguridad de endpoints: Flask-Limiter
- Frontend: Jinja2 + HTML + CSS + JavaScript
- Visualización: FullCalendar + Chart.js

## Estructura actual del proyecto

- `app.py`: rutas Flask, validaciones y flujo principal.
- `base_datos.py`: modelos y reglas de negocio (citas, empleados, servicios, pagos).
- `configuracion.py`: variables de entorno, límites y patrones de validación.
- `servicio_correo.py`: envío SMTP de correos.
- `servicio_recordatorios.py`: tarea periódica de recordatorios.
- `barberia.db`: archivo SQLite.
- `setup_windows.bat`: configuración inicial en Windows (venv + dependencias).
- `run_windows.bat`: ejecución rápida en Windows.
- `templates/`: vistas Jinja2.
- `static/js/main.js`: lógica frontend.
- `static/css/styles.css`: estilos globales.

## Plantillas (`templates/`)

- `base.html`: layout base y navegación.
- `inicio.html`: vista pública de reservas.
- `pagina_pago.html`: carga de comprobante de pago.
- `admin_ingreso.html`: login de administración.
- `admin_panel.html`: dashboard administrativo.

### 1) Configuración inicial 

Ejecuta `setup_windows.bat` para crear el entorno virtual e instalar dependencias.

Opciones para ejecutarlo:

- Doble clic sobre el archivo `setup_windows.bat`.
- Desde terminal en la carpeta del proyecto:

### 2) Ejecutar la aplicación

Usa `run_windows.bat` o ejecutar app.py en vscode cada vez que quieras iniciar el sistema.

Opciones para ejecutarlo:

- Doble clic sobre el archivo `run_windows.bat`.
- Desde terminal en la carpeta del proyecto.

## Configuración (`.env`)

Configura al menos:

- `SECRET_KEY`
- `ADMIN_PASSWORD`
- `BCV_USD_RATE`
- Variables SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`)
- Variables de pago (`PAYMENT_RECEIVER_BANK`, `PAYMENT_RECEIVER_PHONE`, `PAYMENT_RECEIVER_ID`, `PAYMENT_RECEIVER_NAME`, `PAYMENT_REFERENCE_PREFIX`)

## Notas importantes

- Al iniciar desde cero, la base crea empleados y servicios iniciales automáticamente.
- Para vaciar datos y comenzar limpio, elimina `barberia.db` y vuelve a ejecutar la app.
- Los precios de servicios se gestionan desde el panel admin y se guardan en la tabla `services`.

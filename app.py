from datetime import datetime, timedelta
from hmac import compare_digest
from urllib.parse import urlencode

from flask import Flask, render_template, request, jsonify, redirect, url_for, flash, session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from configuracion import (
    SECRET_KEY,
    ADMIN_PASSWORD,
    PAYMENT_RECEIVER_BANK,
    PAYMENT_RECEIVER_PHONE,
    PAYMENT_RECEIVER_ID,
    PAYMENT_RECEIVER_NAME,
    PAYMENT_REFERENCE_PREFIX,
    PAYMENT_PENDING_MINUTES,
    obtener_tasa_bcv_usd,
    PATRON_EMAIL,
    ESTADOS_FILTRO_PERMITIDOS,
    DECISIONES_PAGO_PERMITIDAS,
    MAX_LONGITUD_NOMBRE_CLIENTE,
    MAX_LONGITUD_EMAIL,
    MAX_LONGITUD_NOMBRE_EMPLEADO,
    MAX_LONGITUD_EMAIL_EMPLEADO,
    MAX_LONGITUD_CLAVE,
    MAX_LONGITUD_BANCO_PAGO,
    MAX_LONGITUD_TELEFONO_PAGO,
    MAX_LONGITUD_CEDULA_RIF_PAGO,
    MAX_LONGITUD_NOMBRE_SERVICIO,
)
from base_datos import (
    init_db,
    get_employees,
    get_services,
    create_employee,
    create_service,
    update_service,
    delete_service,
    update_employee,
    delete_employee,
    get_available_slots,
    create_appointment,
    submit_payment_proof,
    review_payment_submission,
    get_appointment_with_details,
    get_payment_remaining_seconds,
    get_appointments_for_admin,
    get_admin_metrics,
    update_appointment_status,
)
from servicio_correo import send_reservation_confirmation
from servicio_recordatorios import start_scheduler

app = Flask(__name__)
app.secret_key = SECRET_KEY
limiter = Limiter(
    key_func=get_remote_address,
    app=app,
    default_limits=["200 per day", "60 per hour"],
    storage_uri="memory://",
)

COLORES_EMPLEADOS = {
    "Ana": "#8b5cf6",
    "Carlos": "#0ea5e9",
    "Luis": "#f59e0b",
}
COLORES_RESPALDO = ["#22c55e", "#ef4444", "#ec4899", "#14b8a6", "#6366f1"]


def _admin_autenticado():
    return bool(session.get("is_admin"))


def _parsear_fecha(date_str: str):
    datetime.strptime(date_str, "%Y-%m-%d")


def _parsear_hora(time_str: str):
    datetime.strptime(time_str, "%H:%M")


def _email_valido(value: str):
    return bool(value) and len(value) <= MAX_LONGITUD_EMAIL and PATRON_EMAIL.match(value) is not None


def _entero_positivo(value: str):
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _leyenda_colores_empleados(empleados):
    leyenda = []
    colores_asignados = {}

    for empleado in empleados:
        color = COLORES_EMPLEADOS.get(empleado.name)
        if not color:
            if empleado.name not in colores_asignados:
                colores_asignados[empleado.name] = COLORES_RESPALDO[len(colores_asignados) % len(COLORES_RESPALDO)]
            color = colores_asignados[empleado.name]

        leyenda.append(
            {
                "nombre": empleado.name,
                "color": color,
            }
        )

    return leyenda


@app.route("/")
def home():
    employees = get_employees()
    services = get_services()
    bcv_usd_rate = obtener_tasa_bcv_usd()
    price_board = [
        {
            "service_name": service.name,
            "duration": service.duration_minutes,
            "price_usd": float(service.price_usd),
            "price_bcv": round(float(service.price_usd) * bcv_usd_rate, 2),
        }
        for service in services
    ]

    return render_template(
        "inicio.html",
        employees=employees,
        services=[service.name for service in services],
        service_catalog={service.name: service.duration_minutes for service in services},
        bcv_usd_rate=bcv_usd_rate,
        price_board=price_board,
    )


@app.get("/api/availability")
@limiter.limit("40 per minute")
def availability():
    date_str = request.args.get("date", "")
    employee_id = request.args.get("employee_id", "")
    service_name = request.args.get("service_name", "").strip()

    if not date_str or not employee_id or not service_name:
        return jsonify({"slots": [], "error": "Debes seleccionar servicio, fecha y empleado."}), 400

    if service_name not in {service.name for service in get_services()}:
        return jsonify({"slots": [], "error": "Servicio inválido."}), 400

    try:
        _parsear_fecha(date_str)
        employee_id_int = int(employee_id)
        if employee_id_int <= 0:
            raise ValueError
    except ValueError:
        return jsonify({"slots": [], "error": "Parámetros inválidos."}), 400

    slots = get_available_slots(date_str, employee_id_int, service_name)
    return jsonify({"slots": slots})


@app.post("/book")
@limiter.limit("10 per minute")
def book():
    client_name = request.form.get("client_name", "").strip()
    client_email = request.form.get("client_email", "").strip()
    service_name = request.form.get("service_name", "").strip()
    employee_id = request.form.get("employee_id", "").strip()
    date_str = request.form.get("date", "").strip()
    time_str = request.form.get("time", "").strip()

    if not all([client_name, client_email, service_name, employee_id, date_str, time_str]):
        flash("Completa todos los campos para reservar.", "error")
        return redirect(url_for("home"))

    if len(client_name) > MAX_LONGITUD_NOMBRE_CLIENTE:
        flash("El nombre del cliente es demasiado largo.", "error")
        return redirect(url_for("home"))

    if not _email_valido(client_email.lower()):
        flash("El correo del cliente es inválido.", "error")
        return redirect(url_for("home"))

    services = get_services()
    if service_name not in [s.name for s in services]:
        flash("Servicio inválido.", "error")
        return redirect(url_for("home"))

    try:
        employee_id_int = int(employee_id)
        if employee_id_int <= 0:
            raise ValueError
        _parsear_fecha(date_str)
        _parsear_hora(time_str)
    except ValueError:
        flash("Fecha u hora inválida.", "error")
        return redirect(url_for("home"))

    success, message, appointment_id = create_appointment(
        client_name=client_name,
        client_email=client_email,
        service_name=service_name,
        employee_id=employee_id_int,
        date_str=date_str,
        time_str=time_str,
    )

    if success:
        flash(message, "success")
        return redirect(url_for("payment_page", appointment_id=appointment_id))

    flash(message, "success" if success else "error")
    return redirect(url_for("home"))


@app.get("/payment/<int:appointment_id>")
def payment_page(appointment_id: int):
    appointment = get_appointment_with_details(appointment_id)

    if not appointment:
        flash("No se encontró la cita para registrar pago.", "error")
        return redirect(url_for("home"))

    if appointment["status"] == "pending_payment":
        remaining_seconds = get_payment_remaining_seconds(appointment, PAYMENT_PENDING_MINUTES)
        if remaining_seconds <= 0:
            update_appointment_status(appointment_id, "canceled")
            flash("El tiempo para completar el pago expiró. Reserva nuevamente.", "error")
            return redirect(url_for("home"))
    else:
        remaining_seconds = 0

    if appointment["status"] != "pending_payment":
        flash("Esta cita ya no está pendiente de pago.", "error")
        return redirect(url_for("home"))

    try:
        created_at = datetime.strptime(appointment["created_at"], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        update_appointment_status(appointment_id, "canceled")
        flash("La cita tiene datos inválidos y fue cancelada por seguridad.", "error")
        return redirect(url_for("home"))

    expires_at = created_at + timedelta(minutes=PAYMENT_PENDING_MINUTES)
    bcv_usd_rate = obtener_tasa_bcv_usd()
    service_price_lookup = {service.name: float(service.price_usd) for service in get_services()}
    amount_usd = service_price_lookup.get(appointment["service_name"], 0)
    amount_bcv = round(amount_usd * bcv_usd_rate, 2)

    return render_template(
        "pagina_pago.html",
        appointment=appointment,
        payment_pending_minutes=PAYMENT_PENDING_MINUTES,
        payment_remaining_seconds=remaining_seconds,
        payment_expires_at=expires_at.strftime("%Y-%m-%d %H:%M:%S"),
        payment_amount_usd=amount_usd,
        payment_amount_bcv=amount_bcv,
        bcv_usd_rate=bcv_usd_rate,
        payment_receiver={
            "bank": PAYMENT_RECEIVER_BANK,
            "phone": PAYMENT_RECEIVER_PHONE,
            "id": PAYMENT_RECEIVER_ID,
            "name": PAYMENT_RECEIVER_NAME,
            "reference": f"{PAYMENT_REFERENCE_PREFIX}-{appointment_id}",
        },
    )


@app.post("/payment/<int:appointment_id>/submit")
@limiter.limit("10 per minute")
def payment_submit(appointment_id: int):
    payment_last4 = request.form.get("payment_last4", "")
    payment_bank = request.form.get("payment_bank", "")
    payment_phone = request.form.get("payment_phone", "")
    payment_payer_id = request.form.get("payment_payer_id", "")
    payment_datetime = request.form.get("payment_datetime", "")

    if len(payment_bank.strip()) > MAX_LONGITUD_BANCO_PAGO:
        flash("El banco emisor es demasiado largo.", "error")
        return redirect(url_for("payment_page", appointment_id=appointment_id))

    if len(payment_phone.strip()) > MAX_LONGITUD_TELEFONO_PAGO:
        flash("El teléfono emisor es demasiado largo.", "error")
        return redirect(url_for("payment_page", appointment_id=appointment_id))

    if len(payment_payer_id.strip()) > MAX_LONGITUD_CEDULA_RIF_PAGO:
        flash("La cédula/RIF emisor es demasiado larga.", "error")
        return redirect(url_for("payment_page", appointment_id=appointment_id))

    success, message = submit_payment_proof(
        appointment_id=appointment_id,
        payment_last4=payment_last4,
        payment_bank=payment_bank,
        payment_phone=payment_phone,
        payment_payer_id=payment_payer_id,
        payment_datetime=payment_datetime,
    )

    flash(message, "success" if success else "error")

    if success:
        return redirect(url_for("home"))

    return redirect(url_for("payment_page", appointment_id=appointment_id))


@app.route("/admin/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def admin_login():
    if request.method == "POST":
        password = request.form.get("password", "")
        if len(password) > MAX_LONGITUD_CLAVE:
            flash("Clave incorrecta.", "error")
            return render_template("admin_ingreso.html")

        if compare_digest(password, ADMIN_PASSWORD):
            session["is_admin"] = True
            return redirect(url_for("admin_dashboard"))

        flash("Clave incorrecta.", "error")

    return render_template("admin_ingreso.html")


@app.get("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.get("/admin")
def admin_dashboard():
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    filter_date = request.args.get("date", "").strip()
    filter_employee = request.args.get("employee_id", "").strip()
    filter_status = request.args.get("status", "").strip().lower()

    if filter_date:
        try:
            _parsear_fecha(filter_date)
        except ValueError:
            flash("La fecha de filtro es inválida.", "error")
            filter_date = ""

    if filter_status and filter_status not in ESTADOS_FILTRO_PERMITIDOS:
        flash("El estado de filtro no es válido.", "error")
        filter_status = ""

    employee_id = None
    if filter_employee:
        employee_id = _entero_positivo(filter_employee)
        if employee_id is None:
            flash("El empleado de filtro no es válido.", "error")
            filter_employee = ""

    employees = get_employees()
    services = get_services()
    leyenda_colores = _leyenda_colores_empleados(employees)

    appointments = get_appointments_for_admin(
        date_str=filter_date or None,
        employee_id=employee_id,
        status=filter_status or None,
    )
    metrics = get_admin_metrics(
        date_str=filter_date or None,
        employee_id=employee_id,
        status=filter_status or None,
    )

    return render_template(
        "admin_panel.html",
        appointments=appointments,
        employees=employees,
        services=services,
        leyenda_colores=leyenda_colores,
        metrics=metrics,
        filters={
            "date": filter_date,
            "employee_id": filter_employee,
            "status": filter_status,
        },
    )


@app.post("/admin/employees")
@limiter.limit("20 per minute")
def admin_add_employee():
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    employee_name = request.form.get("employee_name", "")
    employee_email = request.form.get("employee_email", "")

    if len(employee_name.strip()) > MAX_LONGITUD_NOMBRE_EMPLEADO:
        flash("El nombre del empleado es demasiado largo.", "error")
        return redirect(url_for("admin_dashboard"))

    normalized_email = employee_email.strip().lower()
    if normalized_email and (
        len(normalized_email) > MAX_LONGITUD_EMAIL_EMPLEADO
        or not _email_valido(normalized_email)
    ):
        flash("El correo del empleado es inválido.", "error")
        return redirect(url_for("admin_dashboard"))

    success, message = create_employee(employee_name, employee_email)
    flash(message, "success" if success else "error")

    return redirect(url_for("admin_dashboard"))


@app.post("/admin/services")
@limiter.limit("20 per minute")
def admin_add_service():
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    service_name = request.form.get("service_name", "")
    service_duration = request.form.get("service_duration", "").strip()
    service_price = request.form.get("service_price", "").strip()

    if len(service_name.strip()) > MAX_LONGITUD_NOMBRE_SERVICIO:
        flash("El nombre del servicio es demasiado largo.", "error")
        return redirect(url_for("admin_dashboard"))

    try:
        duration_minutes = int(service_duration)
    except (TypeError, ValueError):
        flash("La duración del servicio debe ser un número entero.", "error")
        return redirect(url_for("admin_dashboard"))

    try:
        price_usd = float(service_price)
    except (TypeError, ValueError):
        flash("El precio del servicio debe ser un número válido.", "error")
        return redirect(url_for("admin_dashboard"))

    success, message = create_service(service_name, duration_minutes, price_usd)
    flash(message, "success" if success else "error")

    return redirect(url_for("admin_dashboard"))


@app.post("/admin/services/<int:service_id>/edit")
@limiter.limit("30 per minute")
def admin_edit_service(service_id: int):
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    service_name = request.form.get("service_name", "")
    service_duration = request.form.get("service_duration", "").strip()
    service_price = request.form.get("service_price", "").strip()

    if len(service_name.strip()) > MAX_LONGITUD_NOMBRE_SERVICIO:
        flash("El nombre del servicio es demasiado largo.", "error")
        return redirect(url_for("admin_dashboard"))

    try:
        duration_minutes = int(service_duration)
    except (TypeError, ValueError):
        flash("La duración del servicio debe ser un número entero.", "error")
        return redirect(url_for("admin_dashboard"))

    try:
        price_usd = float(service_price)
    except (TypeError, ValueError):
        flash("El precio del servicio debe ser un número válido.", "error")
        return redirect(url_for("admin_dashboard"))

    success, message = update_service(service_id, service_name, duration_minutes, price_usd)
    flash(message, "success" if success else "error")

    return redirect(url_for("admin_dashboard"))


@app.post("/admin/services/<int:service_id>/delete")
@limiter.limit("20 per minute")
def admin_delete_service(service_id: int):
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    success, message = delete_service(service_id)
    flash(message, "success" if success else "error")

    return redirect(url_for("admin_dashboard"))


@app.post("/admin/employees/<int:employee_id>/edit")
@limiter.limit("30 per minute")
def admin_edit_employee(employee_id: int):
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    employee_name = request.form.get("employee_name", "")
    employee_email = request.form.get("employee_email", "")

    if len(employee_name.strip()) > MAX_LONGITUD_NOMBRE_EMPLEADO:
        flash("El nombre del empleado es demasiado largo.", "error")
        return redirect(url_for("admin_dashboard"))

    normalized_email = employee_email.strip().lower()
    if normalized_email and (
        len(normalized_email) > MAX_LONGITUD_EMAIL_EMPLEADO
        or not _email_valido(normalized_email)
    ):
        flash("El correo del empleado es inválido.", "error")
        return redirect(url_for("admin_dashboard"))

    success, message = update_employee(employee_id, employee_name, employee_email)
    flash(message, "success" if success else "error")

    return redirect(url_for("admin_dashboard"))


@app.post("/admin/employees/<int:employee_id>/delete")
@limiter.limit("20 per minute")
def admin_delete_employee(employee_id: int):
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    success, message = delete_employee(employee_id)
    flash(message, "success" if success else "error")

    return redirect(url_for("admin_dashboard"))


@app.post("/admin/appointments/<int:appointment_id>/status")
@limiter.limit("30 per minute")
def admin_update_appointment_status(appointment_id: int):
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    new_status = request.form.get("status", "").strip().lower()
    success, message = update_appointment_status(appointment_id, new_status)
    flash(message, "success" if success else "error")

    query_params = {
        "date": request.form.get("filter_date", "").strip(),
        "employee_id": request.form.get("filter_employee_id", "").strip(),
        "status": request.form.get("filter_status", "").strip(),
    }
    filtered_params = {key: value for key, value in query_params.items() if value}
    redirect_url = url_for("admin_dashboard")

    if filtered_params:
        redirect_url = f"{redirect_url}?{urlencode(filtered_params)}"

    return redirect(redirect_url)


@app.post("/admin/appointments/<int:appointment_id>/payment")
@limiter.limit("30 per minute")
def admin_review_payment(appointment_id: int):
    if not _admin_autenticado():
        return redirect(url_for("admin_login"))

    decision = request.form.get("decision", "").strip().lower()
    if decision not in DECISIONES_PAGO_PERMITIDAS:
        flash("Acción de pago inválida.", "error")
        return redirect(url_for("admin_dashboard"))

    success, message = review_payment_submission(appointment_id, decision)

    if success and decision == "approve":
        appointment = get_appointment_with_details(appointment_id)
        if appointment:
            send_reservation_confirmation(
                client_email=appointment["client_email"],
                client_name=appointment["client_name"],
                service_name=appointment["service_name"],
                employee_name=appointment["employee_name"],
                appointment_datetime=appointment["appointment_datetime"],
            )

    flash(message, "success" if success else "error")

    query_params = {
        "date": request.form.get("filter_date", "").strip(),
        "employee_id": request.form.get("filter_employee_id", "").strip(),
        "status": request.form.get("filter_status", "").strip(),
    }
    filtered_params = {key: value for key, value in query_params.items() if value}
    redirect_url = url_for("admin_dashboard")

    if filtered_params:
        redirect_url = f"{redirect_url}?{urlencode(filtered_params)}"

    return redirect(redirect_url)


@app.get("/api/admin/appointments")
@limiter.limit("30 per minute")
def admin_appointments_api():
    if not _admin_autenticado():
        return jsonify({"error": "No autorizado"}), 401

    appointments = get_appointments_for_admin()
    events = []
    assigned_fallback = {}

    for item in appointments:
        appointment_datetime = item["appointment_datetime"]
        start_iso = appointment_datetime.replace(" ", "T", 1)
        employee_name = item["employee_name"]
        event_color = COLORES_EMPLEADOS.get(employee_name)

        if not event_color:
            if employee_name not in assigned_fallback:
                assigned_fallback[employee_name] = COLORES_RESPALDO[len(assigned_fallback) % len(COLORES_RESPALDO)]
            event_color = assigned_fallback[employee_name]

        events.append(
            {
                "id": item["id"],
                "title": f"{item['service_name']} - {employee_name}",
                "start": start_iso,
                "backgroundColor": event_color,
                "borderColor": event_color,
                "textColor": "#ffffff",
                "extendedProps": {
                    "client_name": item["client_name"],
                    "client_email": item["client_email"],
                    "status": item["status"],
                    "employee_name": employee_name,
                },
            }
        )

    return jsonify(events)


@app.errorhandler(429)
def rate_limit_exceeded(_error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Demasiadas solicitudes. Intenta de nuevo en unos segundos."}), 429

    flash("Demasiados intentos. Espera un momento e inténtalo nuevamente.", "error")
    return redirect(request.referrer or url_for("home"))


if __name__ == "__main__":
    init_db()
    start_scheduler()
    app.run(debug=True)

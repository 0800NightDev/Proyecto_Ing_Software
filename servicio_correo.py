import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from configuracion import SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_USE_TLS, SMTP_FROM


def can_send_emails():
    return all([SMTP_HOST, SMTP_USER, SMTP_PASSWORD, SMTP_FROM])


def _send_email(to_email: str, subject: str, body: str):
    if not can_send_emails():
        return False

    mensaje = MIMEMultipart("alternative")
    mensaje["Subject"] = subject
    mensaje["From"] = SMTP_FROM
    mensaje["To"] = to_email

    mensaje.attach(MIMEText(body, "plain", "utf-8"))

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
            if SMTP_USE_TLS:
                smtp.starttls()
            smtp.login(SMTP_USER, SMTP_PASSWORD)
            smtp.sendmail(SMTP_FROM, [to_email], mensaje.as_string())
    except Exception:
        return False

    return True


def send_reservation_confirmation(client_email: str, client_name: str, service_name: str, employee_name: str, appointment_datetime: str):
    body = (
        f"Hola {client_name},\n\n"
        "Tu reserva fue confirmada con éxito.\n"
        f"Servicio: {service_name}\n"
        f"Empleado: {employee_name}\n"
        f"Fecha y hora: {appointment_datetime}\n\n"
        "Gracias por reservar con nosotros."
    )

    return _send_email(
        to_email=client_email,
        subject="Confirmación de tu cita en la barbería",
        body=body,
    )


def send_reservation_reminder(client_email: str, client_name: str, service_name: str, employee_name: str, appointment_datetime: str):

    body = (
        f"Hola {client_name},\n\n"
        f"Te recordamos tu cita:\n"
        f"Servicio: {service_name}\n"
        f"Empleado: {employee_name}\n"
        f"Fecha y hora: {appointment_datetime}\n\n"
        "¡Te esperamos!"
    )

    return _send_email(
        to_email=client_email,
        subject="Recordatorio de tu cita en la barbería",
        body=body,
    )

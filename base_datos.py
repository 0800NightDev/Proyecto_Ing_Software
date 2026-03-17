from contextlib import contextmanager
from collections import Counter
from datetime import datetime, date, time, timedelta
import re

from sqlalchemy import String, Integer, Float, ForeignKey, UniqueConstraint, create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import declarative_base, mapped_column, Mapped, relationship, sessionmaker

from configuracion import (
    DB_PATH,
    BUSINESS_OPEN_HOUR,
    BUSINESS_CLOSE_HOUR,
    SLOT_DURATION_MINUTES,
    PAYMENT_PENDING_MINUTES,
    PATRON_EMAIL,
    PATRON_CEDULA_RIF_VE,
    MAX_LONGITUD_NOMBRE_CLIENTE,
    MAX_LONGITUD_EMAIL,
    MAX_LONGITUD_NOMBRE_EMPLEADO,
    MAX_LONGITUD_EMAIL_EMPLEADO,
    MAX_LONGITUD_BANCO_PAGO,
    MAX_LONGITUD_NOMBRE_SERVICIO,
)

SERVICE_CATALOG = {
    "Corte de pelo": 45,
    "Corte de barba": 30,
    "Manicura": 60,
}
SERVICE_PRICE_USD = {
    "Corte de pelo": 8.0,
    "Corte de barba": 6.0,
    "Manicura": 10.0,
}
SERVICES = list(SERVICE_CATALOG.keys())
ALLOWED_APPOINTMENT_STATUS = {"pending_payment", "scheduled", "completed", "canceled"}

DATE_FORMAT = "%Y-%m-%d"
DATETIME_FORMAT = "%Y-%m-%d %H:%M"
CREATED_AT_FORMAT = "%Y-%m-%d %H:%M:%S"

Base = declarative_base()

sqlite_url = f"sqlite:///{DB_PATH.resolve().as_posix()}"
engine = create_engine(sqlite_url, future=True, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, nullable=True)

    appointments: Mapped[list["Appointment"]] = relationship(back_populates="employee")


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False)

    appointments: Mapped[list["Appointment"]] = relationship(back_populates="client")


class Service(Base):
    __tablename__ = "services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    price_usd: Mapped[float] = mapped_column(Float, nullable=False)


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (UniqueConstraint("employee_id", "appointment_datetime", name="uq_employee_datetime"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False)
    service_name: Mapped[str] = mapped_column(String, nullable=False)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False)
    appointment_datetime: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="scheduled")
    reminder_sent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payment_last4: Mapped[str] = mapped_column(String, nullable=True)
    payment_bank: Mapped[str] = mapped_column(String, nullable=True)
    payment_phone: Mapped[str] = mapped_column(String, nullable=True)
    payment_payer_id: Mapped[str] = mapped_column(String, nullable=True)
    payment_datetime: Mapped[str] = mapped_column(String, nullable=True)
    payment_submitted_at: Mapped[str] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)

    client: Mapped[Client] = relationship(back_populates="appointments")
    employee: Mapped[Employee] = relationship(back_populates="appointments")


@contextmanager
def get_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def init_db():
    Base.metadata.create_all(bind=engine)

    with engine.begin() as connection:
        existing_columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info(appointments)")).fetchall()
        }

        extra_columns = {
            "payment_last4": "TEXT",
            "payment_bank": "TEXT",
            "payment_phone": "TEXT",
            "payment_payer_id": "TEXT",
            "payment_datetime": "TEXT",
            "payment_submitted_at": "TEXT",
        }

        for column_name, column_type in extra_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(f"ALTER TABLE appointments ADD COLUMN {column_name} {column_type}"))

    with get_session() as session:
        existing_employees = session.query(Employee).count()
        if existing_employees == 0:
            session.add_all(
                [
                    Employee(name="Luis", email="luis@barberia.local"),
                    Employee(name="Carlos", email="carlos@barberia.local"),
                    Employee(name="Ana", email="ana@barberia.local"),
                ]
            )
            session.commit()

        existing_services = session.query(Service).count()
        if existing_services == 0:
            session.add_all(
                [
                    Service(name="Corte de pelo", duration_minutes=45, price_usd=8.0),
                    Service(name="Corte de barba", duration_minutes=30, price_usd=6.0),
                    Service(name="Manicura", duration_minutes=60, price_usd=10.0),
                ]
            )
            session.commit()

    _refresh_services_cache()


def _refresh_services_cache():
    with get_session() as session:
        rows = session.execute(select(Service).order_by(Service.name.asc())).scalars().all()

    SERVICE_CATALOG.clear()
    SERVICE_PRICE_USD.clear()

    for item in rows:
        SERVICE_CATALOG[item.name] = int(item.duration_minutes)
        SERVICE_PRICE_USD[item.name] = float(item.price_usd)

    SERVICES.clear()
    SERVICES.extend(SERVICE_CATALOG.keys())


def get_services():
    with get_session() as session:
        return session.execute(select(Service).order_by(Service.name.asc())).scalars().all()


def create_service(name: str, duration_minutes: int, price_usd: float):
    normalized_name = name.strip()

    if not normalized_name:
        return False, "El nombre del servicio es obligatorio."

    if len(normalized_name) > MAX_LONGITUD_NOMBRE_SERVICIO:
        return False, "El nombre del servicio es demasiado largo."

    if not isinstance(duration_minutes, int) or duration_minutes <= 0:
        return False, "La duración del servicio debe ser un número entero positivo."

    if duration_minutes > 480:
        return False, "La duración del servicio no puede ser mayor a 480 minutos."

    if price_usd <= 0:
        return False, "El precio del servicio debe ser mayor a 0."

    with get_session() as session:
        existing = session.execute(
            select(Service).where(Service.name == normalized_name)
        ).scalar_one_or_none()

        if existing:
            return False, "Ya existe un servicio con ese nombre."

        session.add(
            Service(
                name=normalized_name,
                duration_minutes=duration_minutes,
                price_usd=round(float(price_usd), 2),
            )
        )
        session.commit()

    _refresh_services_cache()
    return True, "Servicio agregado correctamente."


def update_service(service_id: int, name: str, duration_minutes: int, price_usd: float):
    normalized_name = name.strip()

    if not normalized_name:
        return False, "El nombre del servicio es obligatorio."

    if len(normalized_name) > MAX_LONGITUD_NOMBRE_SERVICIO:
        return False, "El nombre del servicio es demasiado largo."

    if not isinstance(duration_minutes, int) or duration_minutes <= 0:
        return False, "La duración del servicio debe ser un número entero positivo."

    if duration_minutes > 480:
        return False, "La duración del servicio no puede ser mayor a 480 minutos."

    if price_usd <= 0:
        return False, "El precio del servicio debe ser mayor a 0."

    with get_session() as session:
        service = session.get(Service, service_id)
        if not service:
            return False, "Servicio no encontrado."

        duplicate = session.execute(
            select(Service).where(
                Service.name == normalized_name,
                Service.id != service_id,
            )
        ).scalar_one_or_none()

        if duplicate:
            return False, "Ya existe otro servicio con ese nombre."

        old_name = service.name
        service.name = normalized_name
        service.duration_minutes = duration_minutes
        service.price_usd = round(float(price_usd), 2)

        if old_name != normalized_name:
            appointments = session.execute(
                select(Appointment).where(Appointment.service_name == old_name)
            ).scalars().all()
            for appointment in appointments:
                appointment.service_name = normalized_name

        session.commit()

    _refresh_services_cache()
    return True, "Servicio actualizado correctamente."


def delete_service(service_id: int):
    with get_session() as session:
        service = session.get(Service, service_id)
        if not service:
            return False, "Servicio no encontrado."

        has_appointments = session.query(Appointment).filter(Appointment.service_name == service.name).count() > 0
        if has_appointments:
            return False, "No se puede eliminar porque tiene citas asociadas."

        session.delete(service)
        session.commit()

    _refresh_services_cache()
    return True, "Servicio eliminado correctamente."


def get_employees():
    with get_session() as session:
        employees = session.execute(select(Employee).order_by(Employee.name)).scalars().all()
        return employees


def create_employee(name: str, email: str | None = None):
    normalized_name = name.strip()
    normalized_email = (email or "").strip().lower()

    if not normalized_name:
        return False, "El nombre del empleado es obligatorio."

    if len(normalized_name) > MAX_LONGITUD_NOMBRE_EMPLEADO:
        return False, "El nombre del empleado es demasiado largo."

    if normalized_email and (
        len(normalized_email) > MAX_LONGITUD_EMAIL_EMPLEADO
        or PATRON_EMAIL.match(normalized_email) is None
    ):
        return False, "El correo del empleado es inválido."

    with get_session() as session:
        existing = session.execute(
            select(Employee).where(Employee.name == normalized_name)
        ).scalar_one_or_none()

        if existing:
            return False, "Ya existe un empleado con ese nombre."

        session.add(
            Employee(
                name=normalized_name,
                email=normalized_email or None,
            )
        )
        session.commit()

    return True, "Empleado agregado correctamente."


def update_employee(employee_id: int, name: str, email: str | None = None):
    normalized_name = name.strip()
    normalized_email = (email or "").strip().lower()

    if not normalized_name:
        return False, "El nombre del empleado es obligatorio."

    if len(normalized_name) > MAX_LONGITUD_NOMBRE_EMPLEADO:
        return False, "El nombre del empleado es demasiado largo."

    if normalized_email and (
        len(normalized_email) > MAX_LONGITUD_EMAIL_EMPLEADO
        or PATRON_EMAIL.match(normalized_email) is None
    ):
        return False, "El correo del empleado es inválido."

    with get_session() as session:
        employee = session.get(Employee, employee_id)
        if not employee:
            return False, "Empleado no encontrado."

        duplicate = session.execute(
            select(Employee).where(
                Employee.name == normalized_name,
                Employee.id != employee_id,
            )
        ).scalar_one_or_none()

        if duplicate:
            return False, "Ya existe otro empleado con ese nombre."

        employee.name = normalized_name
        employee.email = normalized_email or None
        session.commit()

    return True, "Empleado actualizado correctamente."


def delete_employee(employee_id: int):
    with get_session() as session:
        employee = session.get(Employee, employee_id)
        if not employee:
            return False, "Empleado no encontrado."

        has_appointments = session.query(Appointment).filter(Appointment.employee_id == employee_id).count() > 0
        if has_appointments:
            return False, "No se puede eliminar porque tiene citas asociadas."

        session.delete(employee)
        session.commit()

    return True, "Empleado eliminado correctamente."


def get_service_duration(service_name: str):
    if service_name not in SERVICE_CATALOG:
        _refresh_services_cache()

    return SERVICE_CATALOG.get(service_name)


def _build_daily_slots(target_date: date):
    start_dt = datetime.combine(target_date, time(BUSINESS_OPEN_HOUR, 0))
    end_dt = datetime.combine(target_date, time(BUSINESS_CLOSE_HOUR, 0))

    slots = []
    current = start_dt
    while current < end_dt:
        slots.append(current)
        current += timedelta(minutes=SLOT_DURATION_MINUTES)

    return slots


def get_available_slots(date_str: str, employee_id: int, service_name: str):
    service_duration = get_service_duration(service_name)
    if not service_duration:
        return []

    target_date = datetime.strptime(date_str, DATE_FORMAT).date()
    all_slots = _build_daily_slots(target_date)
    business_end = datetime.combine(target_date, time(BUSINESS_CLOSE_HOUR, 0))

    day_start = f"{date_str} 00:00"
    day_end = f"{date_str} 23:59"

    with get_session() as session:
        busy_rows = session.execute(
            select(Appointment.appointment_datetime, Appointment.service_name).where(
                Appointment.employee_id == employee_id,
                Appointment.status.in_(["scheduled", "pending_payment"]),
                Appointment.appointment_datetime >= day_start,
                Appointment.appointment_datetime <= day_end,
            )
        ).all()

    busy_intervals = []
    for row in busy_rows:
        busy_start = datetime.strptime(row.appointment_datetime, DATETIME_FORMAT)
        busy_duration = get_service_duration(row.service_name) or SLOT_DURATION_MINUTES
        busy_end = busy_start + timedelta(minutes=busy_duration)
        busy_intervals.append((busy_start, busy_end))

    now = datetime.now()
    available = []
    for slot in all_slots:
        if slot <= now:
            continue

        slot_end = slot + timedelta(minutes=service_duration)
        if slot_end > business_end:
            continue

        overlaps = any(slot < busy_end and slot_end > busy_start for busy_start, busy_end in busy_intervals)
        if not overlaps:
            available.append(slot.strftime("%H:%M"))

    return available


def create_appointment(client_name: str, client_email: str, service_name: str, employee_id: int, date_str: str, time_str: str):
    if get_service_duration(service_name) is None:
        return False, "Servicio no válido.", None

    if time_str not in get_available_slots(date_str, employee_id, service_name):
        return False, "El horario ya no está disponible.", None

    appointment_datetime = datetime.strptime(f"{date_str} {time_str}", DATETIME_FORMAT)
    normalized_email = client_email.strip().lower()
    normalized_name = client_name.strip()

    if not normalized_name:
        return False, "El nombre del cliente es obligatorio.", None

    if len(normalized_name) > MAX_LONGITUD_NOMBRE_CLIENTE:
        return False, "El nombre del cliente es demasiado largo.", None

    if len(normalized_email) > MAX_LONGITUD_EMAIL or PATRON_EMAIL.match(normalized_email) is None:
        return False, "El correo del cliente es inválido.", None

    with get_session() as session:
        try:
            client = session.execute(
                select(Client).where(Client.email == normalized_email)
            ).scalar_one_or_none()

            if not client:
                client = Client(name=normalized_name, email=normalized_email)
                session.add(client)
                session.flush()
            elif client.name != normalized_name:
                client.name = normalized_name

            appointment = Appointment(
                client_id=client.id,
                service_name=service_name,
                employee_id=employee_id,
                appointment_datetime=appointment_datetime.strftime(DATETIME_FORMAT),
                status="pending_payment",
                reminder_sent=0,
                created_at=datetime.now().strftime(CREATED_AT_FORMAT),
            )
            session.add(appointment)
            session.commit()
        except IntegrityError:
            session.rollback()
            return False, "El horario ya fue reservado por otro cliente.", None

    return True, "Reserva creada. Completa el pago para confirmarla.", appointment.id


def get_appointment_with_details(appointment_id: int):
    with get_session() as session:
        row = session.execute(
            select(
                Appointment.id,
                Client.name.label("client_name"),
                Client.email.label("client_email"),
                Appointment.service_name,
                Appointment.appointment_datetime,
                Appointment.status,
                Appointment.payment_last4,
                Appointment.payment_bank,
                Appointment.payment_phone,
                Appointment.payment_payer_id,
                Appointment.payment_datetime,
                Appointment.payment_submitted_at,
                Appointment.created_at,
                Appointment.employee_id,
                Employee.name.label("employee_name"),
            )
            .join(Client, Client.id == Appointment.client_id)
            .join(Employee, Employee.id == Appointment.employee_id)
            .where(Appointment.id == appointment_id)
        ).first()

    if not row:
        return None

    item = dict(row._mapping)
    item["service_duration"] = get_service_duration(item["service_name"]) or SLOT_DURATION_MINUTES
    return item


def get_payment_remaining_seconds(appointment: dict, pending_minutes: int = PAYMENT_PENDING_MINUTES):
    try:
        created_at = datetime.strptime(appointment["created_at"], CREATED_AT_FORMAT)
    except (TypeError, ValueError):
        return 0

    expires_at = created_at + timedelta(minutes=pending_minutes)
    remaining = int((expires_at - datetime.now()).total_seconds())
    return max(remaining, 0)


def get_appointments_for_admin(date_str: str | None = None, employee_id: int | None = None, status: str | None = None):
    with get_session() as session:
        query = (
            select(
                Appointment.id,
                Client.name.label("client_name"),
                Client.email.label("client_email"),
                Appointment.service_name,
                Appointment.appointment_datetime,
                Appointment.status,
                Appointment.payment_last4,
                Appointment.payment_bank,
                Appointment.payment_phone,
                Appointment.payment_payer_id,
                Appointment.payment_datetime,
                Appointment.payment_submitted_at,
                Appointment.created_at,
                Appointment.employee_id,
                Employee.name.label("employee_name"),
            )
            .join(Client, Client.id == Appointment.client_id)
            .join(Employee, Employee.id == Appointment.employee_id)
            .order_by(Appointment.appointment_datetime.asc())
        )

        if date_str:
            query = query.where(Appointment.appointment_datetime >= f"{date_str} 00:00")
            query = query.where(Appointment.appointment_datetime <= f"{date_str} 23:59")

        if employee_id:
            query = query.where(Appointment.employee_id == employee_id)

        if status in ALLOWED_APPOINTMENT_STATUS:
            query = query.where(Appointment.status == status)

        rows = session.execute(query).all()

    output = []
    for row in rows:
        item = dict(row._mapping)
        item["service_duration"] = get_service_duration(item["service_name"]) or SLOT_DURATION_MINUTES
        output.append(item)

    return output


def get_pending_reminders():
    now = datetime.now()
    next_24h = now + timedelta(hours=24)
    now_str = now.strftime(DATETIME_FORMAT)
    next_24h_str = next_24h.strftime(DATETIME_FORMAT)

    with get_session() as session:
        rows = session.execute(
            select(
                Appointment.id,
                Client.name.label("client_name"),
                Client.email.label("client_email"),
                Appointment.service_name,
                Appointment.appointment_datetime,
                Employee.name.label("employee_name"),
            )
            .join(Client, Client.id == Appointment.client_id)
            .join(Employee, Employee.id == Appointment.employee_id)
            .where(
                Appointment.status == "scheduled",
                Appointment.reminder_sent == 0,
                Appointment.appointment_datetime > now_str,
                Appointment.appointment_datetime <= next_24h_str,
            )
            .order_by(Appointment.appointment_datetime.asc())
        ).all()

    output = []
    for row in rows:
        item = dict(row._mapping)
        item["service_duration"] = get_service_duration(item["service_name"]) or SLOT_DURATION_MINUTES
        output.append(item)

    return output


def mark_reminder_sent(appointment_id: int):
    with get_session() as session:
        appointment = session.get(Appointment, appointment_id)
        if appointment:
            appointment.reminder_sent = 1
            session.commit()


def update_appointment_status(appointment_id: int, new_status: str):
    if new_status not in ALLOWED_APPOINTMENT_STATUS:
        return False, "Estado inválido."

    with get_session() as session:
        appointment = session.get(Appointment, appointment_id)
        if not appointment:
            return False, "La cita no existe."

        appointment.status = new_status
        session.commit()

    return True, "Estado de cita actualizado correctamente."


def _normalizar_telefono_ve(phone: str):
    digits = "".join(ch for ch in phone if ch.isdigit())

    if digits.startswith("58") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("58") and len(digits) == 13 and digits[2] == "0":
        digits = digits[2:]

    if len(digits) != 11 or not digits.startswith("04"):
        return None

    return digits


def _normalizar_cedula_rif_ve(payer_id: str):
    compact = re.sub(r"\s+", "", payer_id.strip().upper())

    if not PATRON_CEDULA_RIF_VE.match(compact):
        return None

    if compact[0].isdigit():
        return compact

    letter = compact[0]
    digits = "".join(ch for ch in compact[1:] if ch.isdigit())
    return f"{letter}-{digits}"


def submit_payment_proof(
    appointment_id: int,
    payment_last4: str,
    payment_bank: str,
    payment_phone: str,
    payment_payer_id: str,
    payment_datetime: str,
):
    normalized_last4 = payment_last4.strip()
    normalized_bank = payment_bank.strip()
    normalized_phone = _normalizar_telefono_ve(payment_phone)
    normalized_payer_id = _normalizar_cedula_rif_ve(payment_payer_id)
    normalized_payment_datetime = payment_datetime.strip()

    if not normalized_last4.isdigit() or len(normalized_last4) != 4:
        return False, "Los últimos 4 dígitos deben ser numéricos."

    if not all([normalized_bank, payment_phone.strip(), payment_payer_id.strip(), normalized_payment_datetime]):
        return False, "Debes completar todos los datos del pago."

    if len(normalized_bank) > MAX_LONGITUD_BANCO_PAGO:
        return False, "El banco emisor es demasiado largo."

    if not normalized_phone:
        return False, "El teléfono emisor debe ser venezolano válido (ej: 04121234567)."

    if not normalized_payer_id:
        return False, "La cédula/RIF emisor es inválida (ej: V-12345678)."

    try:
        datetime.strptime(normalized_payment_datetime, "%Y-%m-%dT%H:%M")
    except ValueError:
        return False, "Fecha y hora de pago inválida."

    with get_session() as session:
        appointment = session.get(Appointment, appointment_id)
        if not appointment:
            return False, "La cita no existe."

        if appointment.status != "pending_payment":
            return False, "Esta cita ya no está esperando pago."

        created_at = datetime.strptime(appointment.created_at, CREATED_AT_FORMAT)
        expires_at = created_at + timedelta(minutes=PAYMENT_PENDING_MINUTES)
        if datetime.now() > expires_at:
            appointment.status = "canceled"
            session.commit()
            return False, "El tiempo para pagar expiró. Debes crear una nueva reserva."

        appointment.payment_last4 = normalized_last4
        appointment.payment_bank = normalized_bank
        appointment.payment_phone = normalized_phone
        appointment.payment_payer_id = normalized_payer_id
        appointment.payment_datetime = normalized_payment_datetime.replace("T", " ")
        appointment.payment_submitted_at = datetime.now().strftime(CREATED_AT_FORMAT)
        session.commit()

    return True, "Comprobante recibido. Será validado por administración."


def review_payment_submission(appointment_id: int, decision: str):
    normalized_decision = decision.strip().lower()
    if normalized_decision not in {"approve", "reject"}:
        return False, "Acción de pago inválida."

    with get_session() as session:
        appointment = session.get(Appointment, appointment_id)
        if not appointment:
            return False, "La cita no existe."

        if appointment.status != "pending_payment":
            return False, "La cita no está pendiente de pago."

        if normalized_decision == "approve":
            appointment.status = "scheduled"
            appointment.reminder_sent = 0
            session.commit()
            return True, "Pago aprobado y cita confirmada."

        appointment.status = "canceled"
        session.commit()
        return True, "Pago rechazado y cita cancelada."


def get_admin_metrics(date_str: str | None = None, employee_id: int | None = None, status: str | None = None):
    with get_session() as session:
        query = (
            select(
                Appointment.appointment_datetime,
                Appointment.service_name,
                Appointment.status,
                Employee.name.label("employee_name"),
            )
            .join(Employee, Employee.id == Appointment.employee_id)
            .order_by(Appointment.appointment_datetime.asc())
        )

        if date_str:
            query = query.where(Appointment.appointment_datetime >= f"{date_str} 00:00")
            query = query.where(Appointment.appointment_datetime <= f"{date_str} 23:59")

        if employee_id:
            query = query.where(Appointment.employee_id == employee_id)

        if status in ALLOWED_APPOINTMENT_STATUS:
            query = query.where(Appointment.status == status)

        rows = session.execute(query).all()

    total = len(rows)
    if total == 0:
        return {
            "total_appointments": 0,
            "most_requested_service": "-",
            "most_requested_count": 0,
            "top_employee": "-",
            "top_employee_count": 0,
            "status_counts": {"pending_payment": 0, "scheduled": 0, "completed": 0, "canceled": 0},
            "appointments_by_day": [],
        }

    service_counter = Counter(row.service_name for row in rows)
    employee_counter = Counter(row.employee_name for row in rows)
    status_counter = Counter(row.status for row in rows)
    day_counter = Counter(row.appointment_datetime.split(" ")[0] for row in rows)

    most_requested_service, most_requested_count = service_counter.most_common(1)[0]
    top_employee, top_employee_count = employee_counter.most_common(1)[0]

    appointments_by_day = [
        {"date": day, "count": count}
        for day, count in sorted(day_counter.items())
    ]

    return {
        "total_appointments": total,
        "most_requested_service": most_requested_service,
        "most_requested_count": most_requested_count,
        "top_employee": top_employee,
        "top_employee_count": top_employee_count,
        "status_counts": {
            "pending_payment": status_counter.get("pending_payment", 0),
            "scheduled": status_counter.get("scheduled", 0),
            "completed": status_counter.get("completed", 0),
            "canceled": status_counter.get("canceled", 0),
        },
        "appointments_by_day": appointments_by_day,
    }

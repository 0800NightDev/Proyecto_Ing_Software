import os
from pathlib import Path
import re
from typing import Any

from dotenv import load_dotenv, dotenv_values

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=True)

DB_PATH = BASE_DIR / "barberia.db"

SECRET_KEY = os.getenv("SECRET_KEY", "cambia-esta-clave-secreta")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "barberia123")

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").lower() == "true"
SMTP_FROM = os.getenv("SMTP_FROM", SMTP_USER)

PAYMENT_RECEIVER_BANK = os.getenv("PAYMENT_RECEIVER_BANK", "Banco de Venezuela")
PAYMENT_RECEIVER_PHONE = os.getenv("PAYMENT_RECEIVER_PHONE", "0412-0000000")
PAYMENT_RECEIVER_ID = os.getenv("PAYMENT_RECEIVER_ID", "V-00000000")
PAYMENT_RECEIVER_NAME = os.getenv("PAYMENT_RECEIVER_NAME", "Barbería")
PAYMENT_REFERENCE_PREFIX = os.getenv("PAYMENT_REFERENCE_PREFIX", "CITA")
PAYMENT_PENDING_MINUTES = int(os.getenv("PAYMENT_PENDING_MINUTES", "15"))
TASA_BCV_USD = float(os.getenv("BCV_USD_RATE", "36.50"))

_CACHE_TASA_BCV: dict[str, Any] = {
	"mtime": None,
	"value": TASA_BCV_USD,
}


def _parsear_tasa(valor_crudo: Any, valor_por_defecto: float) -> float:
	if valor_crudo is None:
		return valor_por_defecto

	normalized = str(valor_crudo).strip().replace(",", ".")
	try:
		parsed = float(normalized)
	except (TypeError, ValueError):
		return valor_por_defecto

	if parsed <= 0:
		return valor_por_defecto

	return parsed


def obtener_tasa_bcv_usd() -> float:
	env_path = BASE_DIR / ".env"
	try:
		current_mtime = env_path.stat().st_mtime
	except FileNotFoundError:
		return TASA_BCV_USD

	if _CACHE_TASA_BCV["mtime"] == current_mtime:
		return _CACHE_TASA_BCV["value"]

	env_values = dotenv_values(env_path)
	parsed_rate = _parsear_tasa(env_values.get("BCV_USD_RATE"), TASA_BCV_USD)

	_CACHE_TASA_BCV["mtime"] = current_mtime
	_CACHE_TASA_BCV["value"] = parsed_rate
	return parsed_rate


PATRON_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PATRON_CEDULA_RIF_VE = re.compile(r"^(?:[VEJGP]-?\d{6,10}|\d{6,10})$")

ESTADOS_FILTRO_PERMITIDOS = {"pending_payment", "scheduled", "completed", "canceled"}
DECISIONES_PAGO_PERMITIDAS = {"approve", "reject"}

MAX_LONGITUD_NOMBRE_CLIENTE = 16
MAX_LONGITUD_EMAIL = 120
MAX_LONGITUD_NOMBRE_EMPLEADO = 16
MAX_LONGITUD_EMAIL_EMPLEADO = 120
MAX_LONGITUD_CLAVE = 128
MAX_LONGITUD_BANCO_PAGO = 80
MAX_LONGITUD_TELEFONO_PAGO = 20
MAX_LONGITUD_CEDULA_RIF_PAGO = 20
MAX_LONGITUD_NOMBRE_SERVICIO = 40

BUSINESS_OPEN_HOUR = 9
BUSINESS_CLOSE_HOUR = 19
SLOT_DURATION_MINUTES = 30

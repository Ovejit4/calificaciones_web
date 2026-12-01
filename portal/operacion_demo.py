from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class IngresoDemo:
    ejercicio: str
    instrumento: str
    secuencia: str
    mercado: str
    inversionista: str
    corredora: str
    montos: tuple[int, ...]


@dataclass(frozen=True)
class AlertaDemo:
    codigo: str
    instrumento: str
    corredora: str
    factor_anterior: str
    factor_actual: str
    desviacion: str


@dataclass(frozen=True)
class EventoDemo:
    fecha: datetime
    usuario_id: str
    usuario: str
    accion: str
    origen: str
    anterior: str
    nuevo: str
    registro: str


@dataclass(frozen=True)
class RespaldoDemo:
    fecha: datetime
    tamano: str
    cifrado: str
    estado: str


ACCIONES_AUDITORIA = ("Crear", "Modificar", "Eliminar", "Carga masiva", "Cambio de rol")
ESTADOS_RESPALDO = ("Correcto", "Falló")

INGRESOS = (
    IngresoDemo(
        "2025", "FICTICIO-A", "000101", "Santiago", "00.000.901-X", "Corredora Demo A",
        tuple(1000 * numero for numero in range(1, 30)),
    ),
    IngresoDemo(
        "2025", "FICTICIO-B", "000102", "Lima", "00.000.902-X", "Corredora Demo B",
        tuple(250 * numero for numero in range(1, 30)),
    ),
)

ALERTAS = (
    AlertaDemo("AL-DEMO-01", "FICTICIO-A", "Corredora Demo A", "0,1000", "0,1600", "+60 %"),
    AlertaDemo("AL-DEMO-02", "FICTICIO-B", "Corredora Demo B", "0,2000", "0,3300", "+65 %"),
)

EVENTOS = (
    EventoDemo(datetime(2026, 4, 3, 10), "USR-DEMO-01", "Ángela Demo", "Crear", "Ingreso manual", "—", "Registro de muestra", "REG-DEMO-01"),
    EventoDemo(datetime(2026, 4, 3, 11), "USR-DEMO-02", "Bruno Demo", "Modificar", "Ingreso manual", "Factor 8: 0,1000", "Factor 8: 0,1600", "REG-DEMO-01"),
    EventoDemo(datetime(2026, 4, 4, 9), "USR-DEMO-02", "Bruno Demo", "Carga masiva", "Archivo CSV", "—", "Lote de muestra", "LOTE-DEMO-01"),
    EventoDemo(datetime(2026, 4, 5, 9), "USR-DEMO-05", "Administrador Demo", "Cambio de rol", "Administración", "Corredor", "Analista", "USR-DEMO-02"),
    EventoDemo(datetime(2026, 4, 5, 11), "USR-DEMO-01", "Ángela Demo", "Eliminar", "Ingreso manual", "Registro de muestra", "—", "REG-DEMO-02"),
)

RESPALDOS = (
    RespaldoDemo(datetime(2026, 4, 5, 0), "120 MB", "Sí", "Correcto"),
    RespaldoDemo(datetime(2026, 4, 4, 0), "—", "—", "Falló"),
    RespaldoDemo(datetime(2026, 4, 3, 0), "118 MB", "Sí", "Correcto"),
)

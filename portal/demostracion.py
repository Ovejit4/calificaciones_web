from dataclasses import dataclass
from decimal import Decimal


ESTADOS = {
    "pendiente": ("Pendiente", ""),
    "en-revision": ("En revisión", "review"),
    "declarado": ("Declarado", "success"),
}


@dataclass(frozen=True)
class CalificacionDemostracion:
    ejercicio: int
    instrumento: str
    secuencia: str
    mercado: str
    origen: str
    corredora: str
    fuente: str
    factor_8: Decimal
    factor_9: Decimal
    estado: str

    @property
    def estado_texto(self):
        return ESTADOS[self.estado][0]

    @property
    def estado_clase(self):
        return ESTADOS[self.estado][1]


CALIFICACIONES = (
    CalificacionDemostracion(
        2025, "FICTICIO-A", "000101", "Santiago", "Corredor", "Corredora Demo A",
        "Ingreso manual", Decimal("0.15000000"), Decimal("0.08000000"), "declarado",
    ),
    CalificacionDemostracion(
        2025, "FICTICIO-B", "000102", "Lima", "Corredor", "Corredora Demo B",
        "Archivo CSV", Decimal("0.24000000"), Decimal("0.04000000"), "en-revision",
    ),
    CalificacionDemostracion(
        2025, "FICTICIO-C", "000103", "Santiago", "Bolsa", "Corredora Demo A",
        "Sistema de Bolsa", Decimal("0.31000000"), Decimal("0.05000000"), "pendiente",
    ),
    CalificacionDemostracion(
        2024, "FICTICIO-D", "000104", "Colombia", "Corredor", "Corredora Demo B",
        "Archivo CSV", Decimal("0.11000000"), Decimal("0.16000000"), "en-revision",
    ),
)

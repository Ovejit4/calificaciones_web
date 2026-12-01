from dataclasses import dataclass
from datetime import date, datetime


DOCUMENTOS = {
    "dj-1949": "DJ 1949",
    "dj-1922": "DJ 1922",
    "certificado-70": "Certificado 70",
}
ESTADOS_DECLARACION = {
    "pendiente": ("Pendiente", ""),
    "en-revision": ("En revisión", "review"),
    "declarada": ("Declarada", "success"),
}
FORMATOS = {"excel": "Excel", "pdf": "PDF"}
PERIODOS = ("2025", "2024", "2021")


@dataclass(frozen=True)
class DeclaracionDemo:
    tipo: str
    periodo: int
    corredora: str
    cantidad: int
    estado: str
    actualizada: date

    @property
    def documento(self):
        return DOCUMENTOS[self.tipo]

    @property
    def estado_texto(self):
        return ESTADOS_DECLARACION[self.estado][0]

    @property
    def estado_clase(self):
        return ESTADOS_DECLARACION[self.estado][1]


@dataclass(frozen=True)
class DescargaDemo:
    tipo: str
    periodo: int
    generada_por: str
    fecha: datetime
    formato: str

    @property
    def documento(self):
        return DOCUMENTOS[self.tipo]

    @property
    def formato_texto(self):
        return FORMATOS[self.formato]


DECLARACIONES = (
    DeclaracionDemo("dj-1949", 2025, "Corredora Demo A", 8, "pendiente", date(2026, 4, 3)),
    DeclaracionDemo("dj-1922", 2025, "Corredora Demo B", 5, "en-revision", date(2026, 4, 2)),
    DeclaracionDemo("certificado-70", 2025, "Corredora Demo C", 3, "pendiente", date(2026, 4, 1)),
    DeclaracionDemo("dj-1949", 2024, "Corredora Demo B", 6, "declarada", date(2025, 3, 24)),
    DeclaracionDemo("dj-1922", 2024, "Corredora Demo A", 4, "declarada", date(2025, 3, 20)),
)

DESCARGAS = (
    DescargaDemo("dj-1949", 2025, "Administrador Demo", datetime(2026, 4, 3, 10, 0), "excel"),
    DescargaDemo("certificado-70", 2025, "Analista Demo", datetime(2026, 4, 1, 14, 30), "pdf"),
)

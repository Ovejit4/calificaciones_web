"""Corredoras ficticias que aún usa la vista previa de alertas (portal/operacion.py).

Las pantallas de usuarios y corredoras ya usan datos reales
(calificaciones/vistas_admin.py). Borrar este archivo cuando alertas deje de usarlo.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class CorredoraDemo:
    codigo: str
    nombre: str
    rut: str
    mercado: str
    propios: int
    priorizados: int


CORREDORAS = (
    CorredoraDemo("COR-DEMO-A", "Corredora Demo A", "00.000.201-X", "Santiago", 8, 2),
    CorredoraDemo("COR-DEMO-B", "Corredora Demo B", "00.000.202-X", "Lima", 5, 1),
    CorredoraDemo("COR-DEMO-C", "Corredora Demo C", "00.000.203-X", "Colombia", 3, 0),
)

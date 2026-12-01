from dataclasses import dataclass


ROLES = ("Corredor", "Analista", "Auditor", "Administrador")
MERCADOS = ("Santiago", "Lima", "Colombia")
PERMISOS_DEMO = (
    ("Consultar calificaciones", "Sí", "Sí", "Propias", "Sí"),
    ("Importar CSV", "Sí", "Sí", "—", "—"),
    ("Consultar bitácora", "Sí", "—", "—", "Sí"),
    ("Gestionar usuarios y roles", "Sí", "—", "—", "—"),
)


@dataclass(frozen=True)
class UsuarioDemo:
    nombre: str
    rut: str
    corredora: str
    rol: str
    estado: str


@dataclass(frozen=True)
class CorredoraDemo:
    codigo: str
    nombre: str
    rut: str
    mercado: str
    propios: int
    priorizados: int


USUARIOS = (
    UsuarioDemo("Ángela Demo", "00.000.101-X", "Corredora Demo A", "Corredor", "Activo"),
    UsuarioDemo("Bruno Demo", "00.000.102-X", "Corredora Demo B", "Analista", "Activo"),
    UsuarioDemo("Celia Demo", "00.000.103-X", "—", "Auditor", "Activo"),
    UsuarioDemo("Diego Demo", "00.000.104-X", "Corredora Demo C", "Corredor", "Bloqueado"),
)

CORREDORAS = (
    CorredoraDemo("COR-DEMO-A", "Corredora Demo A", "00.000.201-X", "Santiago", 8, 2),
    CorredoraDemo("COR-DEMO-B", "Corredora Demo B", "00.000.202-X", "Lima", 5, 1),
    CorredoraDemo("COR-DEMO-C", "Corredora Demo C", "00.000.203-X", "Colombia", 3, 0),
)

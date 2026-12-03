from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


# Opciones para los estados de archivos
ESTADOS_ARCHIVO = [
    ("PENDIENTE", "Pendiente"),
    ("COMPLETADO", "Completado"),
    ("FALLIDO", "Fallido"),
]


# Clase base: no crea tabla. Las demás clases heredan estos 4 campos.
class Trazabilidad(models.Model):
    creado_en = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(
        "Usuario", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    actualizado_en = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        "Usuario", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        abstract = True


class Corredora(Trazabilidad):
    rut = models.CharField(max_length=12, unique=True)
    razon_social = models.CharField(max_length=150)
    mercado = models.CharField(max_length=50)

    class Meta:
        db_table = "corredora"

    def __str__(self):
        return self.razon_social


class Usuario(Trazabilidad):
    ROLES = [
        ("ADMIN", "Administrador"),
        ("ANALISTA", "Analista"),
        ("CORREDOR", "Corredor"),
        ("AUDITOR", "Auditor"),
    ]

    # Es el id de auth.users (Supabase). La clave foránea se crea con SQL.
    auth_user_id = models.UUIDField(unique=True)
    rut = models.CharField(max_length=12, unique=True)
    nombre = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    rol = models.CharField(max_length=10, choices=ROLES)
    corredora = models.ForeignKey(
        Corredora, on_delete=models.PROTECT, related_name="usuarios"
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "usuario"

    def __str__(self):
        return f"{self.nombre} ({self.rol})"


class ArchivoImportacion(Trazabilidad):
    corredora = models.ForeignKey(
        Corredora, on_delete=models.PROTECT, related_name="importaciones"
    )
    ruta_storage = models.CharField(max_length=500)
    sha256 = models.CharField(max_length=64)
    estado = models.CharField(max_length=15, choices=ESTADOS_ARCHIVO, default="PENDIENTE")
    reporte_errores = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "archivo_importacion"

    def __str__(self):
        return self.ruta_storage


class CalificacionTributaria(Trazabilidad):
    ORIGENES = [
        ("CORREDOR", "Corredor"),
        ("BOLSA", "Bolsa"),
    ]

    corredora = models.ForeignKey(
        Corredora, on_delete=models.PROTECT, related_name="calificaciones"
    )
    ejercicio = models.PositiveSmallIntegerField()
    instrumento = models.CharField(max_length=50)
    secuencia = models.IntegerField()
    mercado = models.CharField(max_length=50)
    origen = models.CharField(max_length=10, choices=ORIGENES)
    estado = models.CharField(max_length=20)
    rut_inversionista = models.CharField(max_length=12)
    archivo_origen = models.ForeignKey(
        ArchivoImportacion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="calificaciones",
    )

    class Meta:
        db_table = "calificacion_tributaria"
        constraints = [
            # Clave de negocio: no se puede repetir esta combinación
            models.UniqueConstraint(
                fields=["corredora", "ejercicio", "mercado", "instrumento", "secuencia", "origen"],
                name="uq_calificacion_negocio",
            ),
        ]

    def __str__(self):
        return f"{self.instrumento} {self.ejercicio} ({self.origen})"


class MontoCalificacion(Trazabilidad):
    calificacion = models.ForeignKey(
        CalificacionTributaria, on_delete=models.CASCADE, related_name="montos"
    )
    numero_monto = models.PositiveSmallIntegerField()
    valor = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        db_table = "monto_calificacion"
        constraints = [
            models.UniqueConstraint(
                fields=["calificacion", "numero_monto"], name="uq_monto_numero"
            ),
            models.CheckConstraint(
                condition=Q(numero_monto__gte=1) & Q(numero_monto__lte=29),
                name="ck_monto_numero_1_29",
            ),
        ]


class FactorCalificacion(Trazabilidad):
    calificacion = models.ForeignKey(
        CalificacionTributaria, on_delete=models.CASCADE, related_name="factores"
    )
    numero_factor = models.PositiveSmallIntegerField()
    valor = models.DecimalField(max_digits=9, decimal_places=8)

    class Meta:
        db_table = "factor_calificacion"
        constraints = [
            models.UniqueConstraint(
                fields=["calificacion", "numero_factor"], name="uq_factor_numero"
            ),
            models.CheckConstraint(
                condition=Q(valor__gte=0) & Q(valor__lte=1),
                name="ck_factor_valor_0_1",
            ),
        ]


# Úsala antes de guardar una calificación (manual o importada).
# factores es un diccionario: {numero_factor: valor}
def validar_suma_factores(factores):
    suma = Decimal("0")
    for numero, valor in factores.items():
        if numero >= 8 and numero <= 16:
            suma = suma + Decimal(str(valor))

    if suma > 1:
        raise ValidationError("La suma de los factores 8 al 16 no puede ser mayor a 1.")


class ReporteTributario(Trazabilidad):
    TIPOS = [
        ("DJ1949", "DJ 1949"),
        ("DJ1922", "DJ 1922"),
        ("CERT70", "Certificado 70"),
    ]

    tipo = models.CharField(max_length=10, choices=TIPOS)
    periodo = models.PositiveSmallIntegerField()
    formato = models.CharField(max_length=10)
    fecha_generacion = models.DateTimeField(auto_now_add=True)
    rut_inversionista = models.CharField(max_length=12, blank=True)
    corredora = models.ForeignKey(
        Corredora, on_delete=models.PROTECT, related_name="reportes"
    )
    generado_por = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, related_name="reportes_generados"
    )
    ruta_storage = models.CharField(max_length=500, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    estado_archivo = models.CharField(
        max_length=15, choices=ESTADOS_ARCHIVO, default="PENDIENTE"
    )
    detalle_error = models.TextField(blank=True)

    class Meta:
        db_table = "reporte_tributario"

    def __str__(self):
        return f"{self.tipo} - {self.periodo}"


class ReporteCalificacion(Trazabilidad):
    # Clave primaria compuesta (requiere Django 5.2 o superior)
    pk = models.CompositePrimaryKey("reporte_id", "calificacion_id")
    reporte = models.ForeignKey(
        ReporteTributario, on_delete=models.CASCADE, related_name="detalle"
    )
    calificacion = models.ForeignKey(
        CalificacionTributaria, on_delete=models.PROTECT, related_name="en_reportes"
    )

    class Meta:
        db_table = "reporte_calificacion"


class BitacoraAuditoria(models.Model):
    fecha_hora = models.DateTimeField(auto_now_add=True)
    accion = models.CharField(max_length=30)
    origen = models.CharField(max_length=30)
    valor_anterior = models.JSONField(null=True, blank=True)
    valor_nuevo = models.JSONField(null=True, blank=True)
    usuario = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, related_name="eventos"
    )
    # Referencia histórica SIN clave foránea (puede no existir ya la calificación)
    calificacion_id = models.BigIntegerField(null=True, blank=True)

    class Meta:
        db_table = "bitacora_auditoria"

    def __str__(self):
        return f"{self.accion} - {self.fecha_hora}"



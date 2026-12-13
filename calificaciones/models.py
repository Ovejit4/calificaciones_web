from decimal import Decimal

from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from . import auditoria
from .validadores import MERCADO_MAX_CARACTERES, validar_factores, validar_rut


# Opciones para los estados de archivos
ESTADOS_ARCHIVO = [
    ("PENDIENTE", "Pendiente"),
    ("COMPLETADO", "Completado"),
    ("FALLIDO", "Fallido"),
]


def dominio(campo, opciones):
    """Condición para una CheckConstraint: el campo solo admite las claves de
    sus choices (M1: la base de datos también rechaza valores fuera del dominio)."""
    return Q(**{f"{campo}__in": [clave for clave, _ in opciones]})


def sha256_valido(campo="sha256"):
    """Condición para una CheckConstraint: 64 caracteres hex en minúsculas
    (hashlib...hexdigest()) o vacío mientras el archivo no existe."""
    return Q(**{f"{campo}__regex": r"^([0-9a-f]{64})?$"})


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
    rut = models.CharField(max_length=12, unique=True, validators=[validar_rut])
    razon_social = models.CharField(max_length=150)
    mercado = models.CharField(max_length=50)

    class Meta:
        db_table = "corredora"

    def __str__(self):
        return self.razon_social


ROLES_USUARIO = [
    ("ADMIN", "Administrador"),
    ("ANALISTA", "Analista"),
    ("CORREDOR", "Corredor"),
    ("AUDITOR", "Auditor"),
]


class Usuario(Trazabilidad):
    ROLES = ROLES_USUARIO

    # Es el id de auth.users (Supabase). La clave foránea se crea con SQL.
    auth_user_id = models.UUIDField(unique=True)
    rut = models.CharField(max_length=12, unique=True, validators=[validar_rut])
    nombre = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    rol = models.CharField(max_length=10, choices=ROLES)
    corredora = models.ForeignKey(
        Corredora, on_delete=models.PROTECT, related_name="usuarios"
    )
    is_active = models.BooleanField(default=True)
    # RF-51: bloqueo manual del Administrador (dura hasta que lo desbloquee).
    bloqueado = models.BooleanField(default=False)
    # RF-04 / D-13: intentos fallidos consecutivos y bloqueo temporal.
    intentos_fallidos = models.PositiveSmallIntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)

    ESTADO_ACTIVO = "activo"
    ESTADO_BLOQUEADO = "bloqueado"
    ESTADO_INACTIVO = "inactivo"
    ESTADOS = [
        (ESTADO_ACTIVO, "Activo"),
        (ESTADO_BLOQUEADO, "Bloqueado"),
        (ESTADO_INACTIVO, "Inactivo"),
    ]

    class Meta:
        db_table = "usuario"
        constraints = [
            models.CheckConstraint(condition=dominio("rol", ROLES_USUARIO), name="ck_usuario_rol"),
        ]

    def __str__(self):
        return f"{self.nombre} ({self.rol})"

    def esta_bloqueado(self, ahora=None):
        """Bloqueo manual o temporal (por intentos fallidos) vigente."""
        if self.bloqueado:
            return True
        ahora = ahora or timezone.now()
        return self.bloqueado_hasta is not None and self.bloqueado_hasta > ahora

    @property
    def estado(self):
        if not self.is_active:
            return self.ESTADO_INACTIVO
        if self.esta_bloqueado():
            return self.ESTADO_BLOQUEADO
        return self.ESTADO_ACTIVO

    def get_estado_display(self):
        return dict(self.ESTADOS)[self.estado]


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
        constraints = [
            models.CheckConstraint(condition=dominio("estado", ESTADOS_ARCHIVO), name="ck_archivo_estado"),
            models.CheckConstraint(condition=sha256_valido(), name="ck_archivo_sha256"),
        ]

    def __str__(self):
        return self.ruta_storage


ORIGENES_CALIFICACION = [
    ("CORREDOR", "Corredor"),
    ("BOLSA", "Bolsa"),
]
# M1: estados de una calificación (el mantenedor, la carga y las alertas solo usan estos).
ESTADOS_CALIFICACION = [
    ("PENDIENTE", "Pendiente"),
    ("EN_REVISION", "En revisión"),
    ("DECLARADO", "Declarado"),
]


class CalificacionTributaria(Trazabilidad):
    ORIGENES = ORIGENES_CALIFICACION

    # Sin índice propio: lo cubre el prefijo de uq_calificacion_negocio (I2).
    corredora = models.ForeignKey(
        Corredora, on_delete=models.PROTECT, related_name="calificaciones", db_index=False
    )
    ejercicio = models.PositiveSmallIntegerField()
    instrumento = models.CharField(max_length=50)
    secuencia = models.IntegerField()
    mercado = models.CharField(max_length=MERCADO_MAX_CARACTERES)
    origen = models.CharField(max_length=10, choices=ORIGENES)
    estado = models.CharField(max_length=20)
    rut_inversionista = models.CharField(max_length=12, validators=[validar_rut])
    archivo_origen = models.ForeignKey(
        ArchivoImportacion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="calificaciones",
    )
    # Aislamiento por usuario: NULL = registro compartido (base de la Bolsa o
    # ingresado por Admin/Analista/CSV); con valor = versión privada de ese
    # Corredor. Solo su dueño (y el Administrador) la ve o la modifica.
    propietario = models.ForeignKey(
        "Usuario", on_delete=models.PROTECT, null=True, blank=True,
        related_name="calificaciones_privadas", db_index=False,
    )

    class Meta:
        db_table = "calificacion_tributaria"
        # (corredora, ejercicio) y la búsqueda por clave de negocio ya los cubre
        # uq_calificacion_negocio por su prefijo; estos cubren lo que no.
        indexes = [
            # Conteos por estado del inicio (conteos_por_estado) y EN_REVISION con alertas.
            models.Index(fields=["estado"], name="ix_calificacion_estado"),
            # Reportes elegibles (ejercicio = periodo, estado <> PENDIENTE) y filtro por ejercicio.
            models.Index(fields=["ejercicio", "estado"], name="ix_calificacion_ejer_estado"),
        ]
        constraints = [
            # Clave de negocio de los registros compartidos: no se puede repetir.
            models.UniqueConstraint(
                fields=["corredora", "ejercicio", "mercado", "instrumento", "secuencia", "origen"],
                condition=Q(propietario__isnull=True),
                name="uq_calificacion_negocio",
            ),
            # Cada Corredor tiene a lo más una versión privada por clave de negocio.
            models.UniqueConstraint(
                fields=["propietario", "corredora", "ejercicio", "mercado", "instrumento", "secuencia", "origen"],
                condition=Q(propietario__isnull=False),
                name="uq_calificacion_privada",
            ),
            # Una versión privada siempre es de origen CORREDOR (nunca de la Bolsa).
            models.CheckConstraint(
                condition=Q(propietario__isnull=True) | Q(origen="CORREDOR"),
                name="ck_calificacion_privada_origen",
            ),
            models.CheckConstraint(condition=dominio("origen", ORIGENES_CALIFICACION), name="ck_calificacion_origen"),
            models.CheckConstraint(condition=dominio("estado", ESTADOS_CALIFICACION), name="ck_calificacion_estado"),
        ]

    def __str__(self):
        return f"{self.instrumento} {self.ejercicio} ({self.origen})"

    def _sincronizar(self, modelo, campo_numero, valores, usuario):
        """Crea, actualiza o (con valor None) elimina filas de factores o montos."""
        borrar = [numero for numero, valor in valores.items() if valor is None]
        if borrar:
            modelo.objects.filter(calificacion=self, **{f"{campo_numero}__in": borrar}).delete()
        for numero, valor in valores.items():
            if valor is None:
                continue
            valor = Decimal(str(valor))
            modelo.objects.update_or_create(
                calificacion=self,
                **{campo_numero: numero},
                defaults={"valor": valor, "actualizado_por": usuario},
                create_defaults={"valor": valor, "creado_por": usuario, "actualizado_por": usuario},
            )

    def guardar_con_factores(self, factores, montos=None, *, usuario, origen=auditoria.ORIGEN_MANUAL, referencia=None):
        """Guarda la calificación con sus factores y montos de forma atómica.

        factores: {numero_factor: valor}; montos: {numero_monto: valor} u omitido.
        Un valor None elimina ese factor o monto.
        usuario: Usuario que realiza la operación (obligatorio, RF-34).
        origen: origen del cambio para la bitácora (ver constantes en auditoria).
        referencia: datos extra para valor_nuevo de la bitácora (por ejemplo
        {"version_de_bolsa_id": 12} al crear una versión de un registro BOLSA).
        Si alguna validación o restricción falla, o no se puede registrar el
        evento de auditoría (RF-36), no queda nada guardado.
        """
        with transaction.atomic():
            anterior = None
            creando = self.pk is None
            if not creando:
                guardada = (
                    CalificacionTributaria.objects.select_for_update()
                    .filter(pk=self.pk)
                    .first()
                )
                if guardada is None:
                    creando = True
                else:
                    anterior = auditoria.instantanea(guardada)

            # Un valor None elimina ese factor o monto. Las reglas se validan
            # sobre el conjunto final (lo guardado más los cambios), para que
            # una actualización parcial no pueda dejar la suma por sobre 1.
            factores_finales = {}
            if not creando:
                factores_finales = {
                    f.numero_factor: f.valor for f in FactorCalificacion.objects.filter(calificacion_id=self.pk)
                }
            for numero, valor in factores.items():
                if valor is None:
                    factores_finales.pop(numero, None)
                else:
                    factores_finales[numero] = valor
            validar_factores(factores_finales)
            if creando:
                self.creado_por = usuario
            self.actualizado_por = usuario
            self.save()
            self._sincronizar(FactorCalificacion, "numero_factor", factores, usuario)
            self._sincronizar(MontoCalificacion, "numero_monto", montos or {}, usuario)

            _registrar_o_revertir(
                usuario,
                auditoria.CREAR if creando else auditoria.MODIFICAR,
                origen,
                calificacion_id=self.pk,
                anterior=anterior,
                nuevo={**auditoria.instantanea(self), **(referencia or {})},
            )
        return self

    def eliminar_auditado(self, *, usuario, origen=auditoria.ORIGEN_MANUAL):
        """Elimina la calificación dejando un evento ELIMINAR en la bitácora.

        Si la calificación está incluida en un reporte, la PROTECT de
        ReporteCalificacion lanza ProtectedError y no queda ni el borrado ni
        el evento.
        """
        with transaction.atomic():
            calificacion_id = self.pk
            anterior = auditoria.instantanea(self)
            _registrar_o_revertir(
                usuario,
                auditoria.ELIMINAR,
                origen,
                calificacion_id=calificacion_id,
                anterior=anterior,
                nuevo=None,
            )
            self.delete()


def _registrar_o_revertir(usuario, accion, origen, **datos):
    """Registra el evento; si falla lanza ErrorAuditoria (revierte la transacción)."""
    auditoria.registrar_o_revertir(usuario, accion, origen, **datos)


class MontoCalificacion(Trazabilidad):
    # Sin índice propio: lo cubre el prefijo de uq_monto_numero (I2).
    calificacion = models.ForeignKey(
        CalificacionTributaria, on_delete=models.CASCADE, related_name="montos", db_index=False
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
    # Sin índice propio: lo cubre el prefijo de uq_factor_numero (I2).
    calificacion = models.ForeignKey(
        CalificacionTributaria, on_delete=models.CASCADE, related_name="factores", db_index=False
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
            # RN-06: los factores van del 8 al 37
            models.CheckConstraint(
                condition=Q(numero_factor__gte=8) & Q(numero_factor__lte=37),
                name="ck_factor_numero_8_37",
            ),
        ]


# Envoltorio compatible: la lógica vive en validadores.validar_factores.
# factores es un diccionario: {numero_factor: valor}
def validar_suma_factores(factores):
    validar_factores(factores)


TIPOS_REPORTE = [
    ("DJ1949", "DJ 1949"),
    ("DJ1922", "DJ 1922"),
    ("CERT70", "Certificado 70"),
]
# Formatos de archivo de los reportes (reportes.FORMATOS usa estas claves).
FORMATOS_REPORTE = [
    ("CSV", "CSV"),
    ("XLSX", "Excel (formato SII)"),
]


class ReporteTributario(Trazabilidad):
    TIPOS = TIPOS_REPORTE

    tipo = models.CharField(max_length=10, choices=TIPOS)
    periodo = models.PositiveSmallIntegerField()
    formato = models.CharField(max_length=10)
    fecha_generacion = models.DateTimeField(auto_now_add=True)
    rut_inversionista = models.CharField(
        max_length=12, blank=True, validators=[validar_rut]
    )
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
        indexes = [
            # Historial: order_by("-fecha_generacion", "-pk") (Admin, Analista, Auditor).
            models.Index(fields=["fecha_generacion", "id"], name="ix_reporte_fecha"),
        ]
        constraints = [
            models.CheckConstraint(condition=dominio("tipo", TIPOS_REPORTE), name="ck_reporte_tipo"),
            models.CheckConstraint(
                condition=dominio("estado_archivo", ESTADOS_ARCHIVO), name="ck_reporte_estado_archivo",
            ),
            models.CheckConstraint(condition=dominio("formato", FORMATOS_REPORTE), name="ck_reporte_formato"),
            models.CheckConstraint(condition=sha256_valido(), name="ck_reporte_sha256"),
        ]

    def __str__(self):
        return f"{self.tipo} - {self.periodo}"

    # Texto corto de la columna "Formato" del historial (image25).
    ETIQUETAS_FORMATO = {"CSV": "CSV", "XLSX": "Excel"}

    @property
    def etiqueta_formato(self):
        return self.ETIQUETAS_FORMATO.get(self.formato, self.formato)


class ReporteCalificacion(Trazabilidad):
    # Clave primaria compuesta (requiere Django 5.2 o superior)
    pk = models.CompositePrimaryKey("reporte_id", "calificacion_id")
    # Sin índice propio: lo cubre el prefijo de la clave primaria (I2).
    reporte = models.ForeignKey(
        ReporteTributario, on_delete=models.CASCADE, related_name="detalle", db_index=False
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
    # Sin usuario (None) en las operaciones automáticas, como el respaldo
    # programado (informe 5.1): se muestran como "Sistema".
    usuario = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, null=True, blank=True, related_name="eventos"
    )
    # Referencia histórica SIN clave foránea (puede no existir ya la calificación)
    calificacion_id = models.BigIntegerField(null=True, blank=True)

    class Meta:
        db_table = "bitacora_auditoria"
        indexes = [
            # Consulta de bitácora: order_by("-fecha_hora", "-pk") y rango de fechas.
            models.Index(fields=["fecha_hora", "id"], name="ix_bitacora_fecha"),
            # Filtro por acción con el mismo orden y lista de acciones (distinct).
            models.Index(fields=["accion", "fecha_hora"], name="ix_bitacora_accion_fecha"),
        ]

    def __str__(self):
        return f"{self.accion} - {self.fecha_hora}"




ESTADOS_ALERTA = [
    ("ABIERTA", "Abierta"),
    ("VALIDADA", "Validada"),
    ("CORREGIDA", "Corregida"),
]


class Alerta(Trazabilidad):
    """Variación de un factor respecto del ejercicio anterior (RF-47 a RF-50)."""

    ESTADOS = ESTADOS_ALERTA

    calificacion = models.ForeignKey(
        CalificacionTributaria, on_delete=models.CASCADE, related_name="alertas"
    )
    calificacion_anterior = models.ForeignKey(
        CalificacionTributaria, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    numero_factor = models.PositiveSmallIntegerField()
    valor_anterior = models.DecimalField(max_digits=9, decimal_places=8)
    valor_actual = models.DecimalField(max_digits=9, decimal_places=8)
    desviacion = models.DecimalField(max_digits=12, decimal_places=8)
    estado = models.CharField(max_length=10, choices=ESTADOS, default="ABIERTA")
    resuelta_por = models.ForeignKey(
        "Usuario", on_delete=models.SET_NULL, null=True, blank=True, related_name="alertas_resueltas"
    )
    resuelta_en = models.DateTimeField(null=True, blank=True)
    comentario = models.TextField(blank=True)
    notificada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "alerta"
        indexes = [models.Index(fields=["estado"], name="ix_alerta_estado")]
        constraints = [
            models.CheckConstraint(condition=dominio("estado", ESTADOS_ALERTA), name="ck_alerta_estado"),
            # Una sola alerta ABIERTA por calificación y factor (alertas.evaluar_alertas
            # actualiza la abierta en vez de crear otra).
            models.UniqueConstraint(
                fields=["calificacion", "numero_factor"],
                condition=Q(estado="ABIERTA"),
                name="uq_alerta_abierta",
            ),
        ]

    def __str__(self):
        return f"Alerta factor {self.numero_factor} de {self.calificacion_id}"


# D6: etiquetas del informe (4.7 / 4.9). Los valores guardados no cambian.
ESTADOS_RESPALDO = [
    ("EN_CURSO", "En curso"),
    ("COMPLETADO", "Correcto"),
    ("FALLIDO", "Falló"),
]
ETIQUETA_FALLO_NOTIFICADO = "Falló · soporte notificado"
TIPOS_RESPALDO = [
    ("PROGRAMADO", "Programado"),
    ("MANUAL", "Manual"),
]


class Respaldo(models.Model):
    """Respaldo de los datos de la aplicación (RF-54 a RF-57)."""

    ESTADOS = ESTADOS_RESPALDO
    TIPOS = TIPOS_RESPALDO

    fecha = models.DateTimeField(default=timezone.now)
    tipo = models.CharField(max_length=10, choices=TIPOS)
    estado = models.CharField(max_length=10, choices=ESTADOS, default="EN_CURSO")
    ruta_storage = models.CharField(max_length=500, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    tamano_bytes = models.BigIntegerField(default=0)
    cifrado = models.CharField(max_length=60, blank=True)
    detalle_error = models.TextField(blank=True)
    solicitado_por = models.ForeignKey(
        "Usuario", on_delete=models.SET_NULL, null=True, blank=True, related_name="respaldos"
    )
    # RF-56: True cuando el correo de alerta del fallo se envió a soporte.
    soporte_notificado = models.BooleanField(default=False)

    class Meta:
        db_table = "respaldo"
        ordering = ["-fecha"]
        indexes = [
            # Historial y último respaldo: order_by("-fecha", "-pk").
            models.Index(fields=["fecha", "id"], name="ix_respaldo_fecha"),
            # Filtro por estado del historial y último COMPLETADO, con el mismo orden.
            models.Index(fields=["estado", "fecha"], name="ix_respaldo_estado_fecha"),
        ]
        constraints = [
            models.CheckConstraint(condition=dominio("estado", ESTADOS_RESPALDO), name="ck_respaldo_estado"),
            models.CheckConstraint(condition=dominio("tipo", TIPOS_RESPALDO), name="ck_respaldo_tipo"),
            models.CheckConstraint(condition=sha256_valido(), name="ck_respaldo_sha256"),
        ]

    def __str__(self):
        return f"Respaldo {self.fecha:%Y-%m-%d %H:%M} ({self.estado})"

    @property
    def etiqueta_estado(self):
        """Texto para mostrar: "Correcto", "En curso", "Falló" o
        "Falló · soporte notificado" (si se envió el correo a soporte)."""
        if self.estado == "FALLIDO" and self.soporte_notificado:
            return ETIQUETA_FALLO_NOTIFICADO
        return self.get_estado_display()

from dataclasses import dataclass
from datetime import datetime

from django import forms
from django.db.models import Count, Max, Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_safe

from calificaciones.acceso import MENSAJE_BLOQUEADA
from calificaciones.forms import ESTADOS_CALIFICACION
from calificaciones.models import ReporteTributario, Respaldo, Usuario
from calificaciones.permisos import (
    olvidar_sesion_iniciada, paginas_permitidas, puede_ver, sesion_expirada, usuario_vigente,
)
from calificaciones.vistas_mantenedor import calificaciones_visibles, conteos_por_estado

# Mientras no exista un modelo de declaración, cada ejercicio con
# calificaciones de una corredora genera una fila por tipo de declaración.
TIPOS_DECLARACION = ReporteTributario.TIPOS
ESTADOS_DECLARACION = {
    "pendiente": ("Pendiente", ""),
    "en-revision": ("En revisión", "review"),
    "declarada": ("Declarada", "success"),
}


@dataclass(frozen=True)
class Declaracion:
    tipo: str
    documento: str
    periodo: int
    corredora: str
    cantidad: int
    estado: str
    actualizada: datetime

    @property
    def estado_texto(self):
        return ESTADOS_DECLARACION[self.estado][0]

    @property
    def estado_clase(self):
        return ESTADOS_DECLARACION[self.estado][1]


def estado_declaracion(pendientes, en_revision, declaradas, cantidad):
    """Estado derivado de sus calificaciones (RF-42).

    Pendiente si alguna está PENDIENTE; si no, En revisión si alguna está
    EN_REVISION; Declarada si todas están DECLARADO. Un estado distinto de
    los tres (por ejemplo heredado de una carga) cuenta como Pendiente.
    """
    if pendientes:
        return "pendiente"
    if en_revision:
        return "en-revision"
    if declaradas == cantidad:
        return "declarada"
    return "pendiente"


def declaraciones_visibles(usuario):
    """Declaraciones derivadas de las calificaciones visibles (RF-41, RF-42)."""
    grupos = (
        calificaciones_visibles(usuario)
        .values("ejercicio", "corredora_id", "corredora__razon_social")
        .annotate(
            cantidad=Count("pk"),
            pendientes=Count("pk", filter=Q(estado="PENDIENTE")),
            en_revision=Count("pk", filter=Q(estado="EN_REVISION")),
            declaradas=Count("pk", filter=Q(estado="DECLARADO")),
            actualizada=Max("actualizado_en"),
        )
        .order_by("-ejercicio", "corredora__razon_social", "corredora_id")
    )
    declaraciones = []
    for grupo in grupos:
        estado = estado_declaracion(
            grupo["pendientes"], grupo["en_revision"], grupo["declaradas"], grupo["cantidad"],
        )
        for tipo, documento in TIPOS_DECLARACION:
            declaraciones.append(Declaracion(
                tipo=tipo, documento=documento, periodo=grupo["ejercicio"],
                corredora=grupo["corredora__razon_social"], cantidad=grupo["cantidad"],
                estado=estado, actualizada=grupo["actualizada"],
            ))
    return declaraciones


class FiltrosDeclaraciones(forms.Form):
    periodo = forms.ChoiceField(label="Período", required=False)
    estado = forms.ChoiceField(
        label="Estado", required=False,
        choices=[("", "Todos"), *((clave, texto) for clave, (texto, _) in ESTADOS_DECLARACION.items())],
    )

    def __init__(self, datos, periodos):
        super().__init__(datos)
        self.fields["periodo"].choices = [("", "Todos")] + [(str(valor), str(valor)) for valor in periodos]


@require_safe
def acceso(request):
    if usuario_vigente(request):
        return redirect("inicio")
    errores = {
        "credenciales": "Credenciales inválidas",
        # El middleware cerró la sesión de un usuario bloqueado por el Administrador.
        "bloqueada": MENSAJE_BLOQUEADA,
    }
    mensaje = errores.get(request.GET.get("error"))
    expirada = sesion_expirada(request)
    if expirada and not mensaje:
        mensaje = "Sesión expirada, ingrese nuevamente"
    aviso = "Contraseña guardada. Ya puedes ingresar." if request.GET.get("aviso") == "clave" else None
    respuesta = render(request, "portal/acceso.html", {"mensaje": mensaje, "aviso": aviso})
    if expirada:
        olvidar_sesion_iniciada(respuesta)
    return respuesta


# D1 (image1f): accesos rápidos del Resumen, en este orden, según la pantalla
# que el rol puede abrir. (pantalla, título, descripción)
ACCIONES_RESUMEN = [
    ("calificaciones", "Buscar y editar calificaciones", "Crear, leer, modificar y eliminar"),
    ("calculo", "Ingresar montos y calcular", "29 campos, factores 8 al 16 ≤ 1"),
    ("carga", "Importar archivo CSV", "Previsualiza antes de confirmar"),
    ("reportes", "Exportar reportes", "DJ 1949, DJ 1922, Certificado 70"),
    ("usuarios", "Asignar roles y permisos", "Analista, Corredor, Auditor"),
    ("corredoras", "Revisar aislamiento por corredor", "Los datos del corredor prevalecen"),
    ("bitacora", "Consultar la bitácora", "Quién, cuándo y qué cambió"),
    ("respaldos", "Restaurar un respaldo", "Copias diarias a medianoche"),
]
ACCION_CONSULTA = ("calificaciones", "Consultar calificaciones", "Solo lectura, con filtros")
ACCION_DECLARACIONES = ("declaraciones", "Estado de declaraciones", "DJ 1949, DJ 1922 y Certificado 70 por período")


def acciones_resumen(usuario):
    """Accesos rápidos del Resumen según paginas_permitidas del rol."""
    permitidas = paginas_permitidas(usuario.rol)
    acciones = []
    for pagina, titulo, descripcion in ACCIONES_RESUMEN:
        if pagina not in permitidas:
            continue
        if pagina == "calificaciones" and not puede_ver(usuario.rol, "calificacion_editar"):
            pagina, titulo, descripcion = ACCION_CONSULTA
        acciones.append({"titulo": titulo, "descripcion": descripcion, "url": reverse(pagina)})
    if "reportes" not in permitidas and "declaraciones" in permitidas:
        pagina, titulo, descripcion = ACCION_DECLARACIONES
        acciones.append({"titulo": titulo, "descripcion": descripcion, "url": reverse(pagina)})
    return acciones


def en_revision_por_anomalia(usuario):
    """Calificaciones EN_REVISION del ámbito con al menos una alerta ABIERTA."""
    return (
        calificaciones_visibles(usuario)
        .filter(estado="EN_REVISION", alertas__estado="ABIERTA")
        .distinct()
        .count()
    )


def usuarios_activos():
    """Usuarios activos y sin bloqueo vigente (manual o temporal)."""
    ahora = timezone.now()
    return (
        Usuario.objects.filter(is_active=True, bloqueado=False)
        .filter(Q(bloqueado_hasta__isnull=True) | Q(bloqueado_hasta__lte=ahora))
        .count()
    )


def ultimo_respaldo():
    return Respaldo.objects.order_by("-fecha", "-pk").first()


def aviso_de_respaldo(respaldo):
    """Aviso "Requiere atención" si el último respaldo falló (solo ADMIN)."""
    if respaldo is None or respaldo.estado != "FALLIDO":
        return None
    fecha = timezone.localtime(respaldo.fecha)
    mensaje = (
        "El respaldo no se completó y se avisó a soporte." if respaldo.soporte_notificado
        else "El respaldo no se completó y no se pudo avisar a soporte."
    )
    return {
        "nivel": "danger",
        "titulo": f"Respaldo del {fecha:%d-%m} falló.",
        "mensaje": mensaje,
        "detalle": mensaje,
        "fecha": respaldo.fecha,
        "estado": respaldo.etiqueta_estado,
        "soporte_notificado": respaldo.soporte_notificado,
        "url": reverse("respaldos"),
        "texto_enlace": "Ver respaldos",
    }


def metricas_resumen(usuario, total, respaldo=None):
    """Indicadores del Resumen: lista de {titulo, valor, detalle, url}."""
    permitidas = paginas_permitidas(usuario.rol)
    ambito = "Vista global: todas las corredoras" if usuario.rol != "CORREDOR" else "De tu corredora"
    metricas = [
        {"titulo": "Calificaciones registradas", "valor": total, "detalle": ambito, "url": reverse("calificaciones")},
        {
            "titulo": "En revisión por anomalía",
            "valor": en_revision_por_anomalia(usuario),
            "detalle": "Con alerta abierta por variación de factores",
            "url": reverse("alertas") if "alertas" in permitidas else f"{reverse('calificaciones')}?estado=EN_REVISION",
        },
    ]
    if usuario.rol == "ADMIN":
        metricas.append({
            "titulo": "Usuarios activos", "valor": usuarios_activos(), "detalle": "Sin bloqueo vigente",
            "url": reverse("usuarios"),
        })
        if respaldo is None:
            metricas.append({
                "titulo": "Último respaldo cifrado", "valor": "—", "detalle": "Aún no hay respaldos",
                "url": reverse("respaldos"), "fecha": None, "estado": "",
            })
        else:
            fecha = timezone.localtime(respaldo.fecha)
            metricas.append({
                "titulo": f"Último respaldo cifrado · {respaldo.etiqueta_estado.lower()}",
                "valor": f"{fecha:%H:%M}",
                "detalle": f"{fecha:%d-%m-%Y}",
                "url": reverse("respaldos"),
                "fecha": respaldo.fecha,
                "estado": respaldo.estado,
            })
    return metricas


@require_safe
def inicio(request):
    # Conteos reales dentro del ámbito del usuario (RF-58).
    usuario = request.usuario
    total, conteos = conteos_por_estado(usuario)
    respaldo = ultimo_respaldo() if usuario.rol == "ADMIN" else None
    return render(request, "portal/inicio.html", {
        "total": total,
        "indicadores": [(clave, texto, conteos[clave]) for clave, (texto, _) in ESTADOS_CALIFICACION.items()],
        "en_revision": conteos["EN_REVISION"],
        # D1 (image1f)
        "metricas_resumen": metricas_resumen(usuario, total, respaldo),
        "aviso_respaldo": aviso_de_respaldo(respaldo),
        "acciones_resumen": acciones_resumen(usuario),
    })


@require_safe
def declaraciones(request):
    todas = declaraciones_visibles(request.usuario)
    periodos = sorted({declaracion.periodo for declaracion in todas}, reverse=True)
    formulario = FiltrosDeclaraciones(request.GET, periodos)
    registros = []
    if formulario.is_valid():
        periodo = formulario.cleaned_data["periodo"]
        estado = formulario.cleaned_data["estado"]
        registros = [
            declaracion for declaracion in todas
            if (not periodo or str(declaracion.periodo) == periodo)
            and (not estado or declaracion.estado == estado)
        ]
    return render(request, "portal/declaraciones.html", {
        "formulario": formulario,
        "declaraciones": registros,
    })

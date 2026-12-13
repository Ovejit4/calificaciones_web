"""Control de acceso del portal (RF-07, RF-09, RF-13, RF-14).

Cada solicitud a una pantalla interna vuelve a leer el Usuario desde la base
de datos: el rol guardado en la sesión no se usa para autorizar.
"""
import logging

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from .models import Usuario

logger = logging.getLogger(__name__)

# Páginas que se pueden ver sin iniciar sesión.
# respaldo_programado lo llama Vercel Cron: la vista exige Bearer CRON_SECRET.
PUBLICAS = {"acceso", "ingresar", "salir", "respaldo_programado", "definir_clave", "salud"}

# Textos del proyecto 1 para el 403; la plantilla 403.html muestra el mensaje
# de la excepción ({{ exception }}).
MENSAJE_403_ROL = "403 Prohibido: Acción no autorizada para su rol"
MENSAJE_403_REGISTRO = "403 Prohibido: No tiene permisos para visualizar este registro"

TODOS = frozenset({"ADMIN", "ANALISTA", "CORREDOR", "AUDITOR"})
# Mantenedor de calificaciones: el Auditor solo consulta (RF-17, RF-18).
ESCRITURA_CALIFICACIONES = frozenset({"ADMIN", "ANALISTA", "CORREDOR"})

# Matriz de privilegios: roles que pueden entrar a cada pantalla.
# Una pantalla interna que no aparezca aquí queda bloqueada para todos.
PERMISOS = {
    "inicio": TODOS,
    "calificaciones": TODOS,
    "calificacion_nueva": ESCRITURA_CALIFICACIONES,
    "calificacion_editar": ESCRITURA_CALIFICACIONES,
    "calificacion_eliminar": ESCRITURA_CALIFICACIONES,
    # "Crear versión" de un registro de la Bolsa (image20).
    "calificacion_version": ESCRITURA_CALIFICACIONES,
    "declaraciones": TODOS,
    "calculo": {"ADMIN", "ANALISTA"},
    # Carga masiva CSV: solo Administrador y Analista (informe 6.2: el
    # Corredor no importa CSV; ingresa sus calificaciones en el mantenedor).
    "carga": {"ADMIN", "ANALISTA"},
    "carga_confirmar": {"ADMIN", "ANALISTA"},
    "alertas": {"ADMIN", "ANALISTA"},
    # Validar o marcar Corregida una alerta (RF-50).
    "alerta_resolver": {"ADMIN", "ANALISTA"},
    "reportes": {"ADMIN", "ANALISTA", "AUDITOR"},
    # Reportes tributarios (RF-44 a RF-46): generan Admin y Analista; el
    # Corredor descarga solo los de su corredora (la vista lo verifica).
    "reporte_generar": {"ADMIN", "ANALISTA"},
    "reporte_descargar": {"ADMIN", "ANALISTA", "AUDITOR", "CORREDOR"},
    "bitacora": {"ADMIN", "AUDITOR"},
    "bitacora_exportar": {"ADMIN", "AUDITOR"},
    "usuarios": {"ADMIN"},
    "usuario_nuevo": {"ADMIN"},
    "usuario_editar": {"ADMIN"},
    "usuario_accion": {"ADMIN"},
    "corredoras": {"ADMIN"},
    "corredora_nueva": {"ADMIN"},
    "corredora_editar": {"ADMIN"},
    "corredora_eliminar": {"ADMIN"},
    "respaldos": {"ADMIN"},
    "respaldo_crear": {"ADMIN"},
    "respaldo_reintentar": {"ADMIN"},
    "respaldo_restaurar": {"ADMIN"},
}

# Cookie sin datos sensibles que indica que hubo una sesión iniciada en este
# navegador. Si llega sin una sesión válida, la sesión expiró (RF-05).
COOKIE_SESION_INICIADA = "nuam_sesion_iniciada"


def puede_ver(rol, pagina):
    return rol in PERMISOS.get(pagina, ())


def paginas_permitidas(rol):
    return {pagina for pagina in PERMISOS if puede_ver(rol, pagina)}


def usuario_vigente(request):
    """Relee el usuario de la sesión. Devuelve None si no hay sesión válida
    o si el usuario ya no está activo o fue bloqueado por el Administrador."""
    usuario_id = request.session.get("usuario_id")
    if not usuario_id:
        return None
    return Usuario.objects.filter(pk=usuario_id, is_active=True, bloqueado=False).first()


def marcar_sesion_iniciada(respuesta):
    respuesta.set_cookie(
        COOKIE_SESION_INICIADA, "1",
        secure=settings.SESSION_COOKIE_SECURE, httponly=True, samesite="Lax",
    )


def olvidar_sesion_iniciada(respuesta):
    respuesta.delete_cookie(COOKIE_SESION_INICIADA, samesite="Lax")


def sesion_expirada(request):
    return request.COOKIES.get(COOKIE_SESION_INICIADA) == "1" and not request.session.get("usuario_id")


def registrar_acceso_denegado(request, usuario, pagina):
    """Punto único donde se registran los intentos sin permiso (RF-10):
    en el log y en la bitácora. Un fallo de la bitácora se registra en el log
    pero no impide responder 403."""
    logger.warning(
        "Acceso denegado: usuario_id=%s rol=%s pagina=%s ruta=%s ip=%s",
        usuario.pk, usuario.rol, pagina, request.path, request.META.get("REMOTE_ADDR"),
    )
    from .auditoria import ACCESO_DENEGADO, ORIGEN_SEGURIDAD, registrar_evento
    from .auditoria import tipo_error as auditoria_tipo_error

    try:
        # Punto de guardado propio: si falla, no deja inválida una transacción externa.
        with transaction.atomic():
            registrar_evento(usuario, ACCESO_DENEGADO, ORIGEN_SEGURIDAD, nuevo={"pagina": pagina})
    except Exception as error:
        logger.error(
            "No se pudo registrar en la bitácora el acceso denegado: usuario_id=%s pagina=%s error=%s",
            usuario.pk, pagina, auditoria_tipo_error(error),
        )


class RequiereSesion:
    """Envía a la pantalla de acceso a quien no tenga sesión válida y
    responde 403 cuando su rol no puede ver la pantalla pedida."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, vista, args, kwargs):
        pagina = request.resolver_match.url_name
        if pagina in PUBLICAS:
            return None

        usuario = usuario_vigente(request)
        if usuario is None:
            if request.session.get("usuario_id"):
                # Había sesión pero el usuario fue desactivado, bloqueado o eliminado.
                usuario_id = request.session["usuario_id"]
                logger.info("Sesión cerrada por usuario inactivo o bloqueado: usuario_id=%s", usuario_id)
                request.session.flush()
                destino = reverse("acceso")
                if Usuario.objects.filter(pk=usuario_id, is_active=True, bloqueado=True).exists():
                    # Bloqueo manual del Administrador (RF-51): se informa en el acceso.
                    destino += "?error=bloqueada"
                respuesta = redirect(destino)
                olvidar_sesion_iniciada(respuesta)
                return respuesta
            return redirect("acceso")

        # El rol vigente es el de la base de datos, no el de la sesión.
        request.usuario = usuario
        if request.session.get("rol") != usuario.rol:
            request.session["rol"] = usuario.rol
        if not puede_ver(usuario.rol, pagina):
            registrar_acceso_denegado(request, usuario, pagina)
            raise PermissionDenied(MENSAJE_403_ROL)
        return None


DETALLE_ROL = {"ADMIN": "Acceso total", "AUDITOR": "Auditor · solo lectura"}


def contador_calificaciones(usuario):
    """Calificaciones visibles para el usuario (solo su ámbito autorizado)."""
    from .vistas_mantenedor import calificaciones_visibles

    return calificaciones_visibles(usuario).count()


def contador_alertas_abiertas(usuario):
    """Alertas ABIERTAS de las calificaciones que el usuario puede ver."""
    from .models import Alerta
    from .vistas_mantenedor import calificaciones_visibles

    return Alerta.objects.filter(estado="ABIERTA", calificacion__in=calificaciones_visibles(usuario)).count()


def sesion(request):
    """Datos de la sesión para las plantillas (nombre, rol, menú y contadores).

    Los contadores del menú se pasan como funciones: la plantilla los evalúa
    solo al dibujar el menú (una consulta COUNT cada uno), y cada uno se
    calcula dentro del ámbito del usuario y solo si puede ver esa pantalla.
    """
    usuario = getattr(request, "usuario", None)
    if usuario is None:
        return {"paginas_permitidas": set()}
    permitidas = paginas_permitidas(usuario.rol)
    datos = {
        "sesion_nombre": usuario.nombre,
        "sesion_rol": usuario.get_rol_display(),
        "sesion_detalle": DETALLE_ROL.get(usuario.rol, usuario.get_rol_display()),
        "sesion_rut": usuario.rut,
        "paginas_permitidas": permitidas,
    }
    if "calificaciones" in permitidas:
        datos["contador_calificaciones"] = lambda: contador_calificaciones(usuario)
    if "alertas" in permitidas:
        datos["contador_alertas"] = lambda: contador_alertas_abiertas(usuario)
    return datos


@require_POST
def salir(request):
    usuario_id = request.session.get("usuario_id")
    request.session.flush()
    if usuario_id:
        logger.info("Cierre de sesión: usuario_id=%s", usuario_id)
    respuesta = redirect("acceso")
    olvidar_sesion_iniciada(respuesta)
    return respuesta

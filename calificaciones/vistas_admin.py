"""Administración de usuarios y corredoras (RF-38, RF-51, RF-52, RF-53).

Solo el Administrador entra (PERMISOS en permisos.py). Cada cambio queda en
la bitácora con origen Administración dentro de la misma transacción: si el
evento no se puede registrar, no se guarda nada.
"""
import logging

from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import auditoria, supabase_auth
from .formularios_admin import (
    MENSAJE_RUT_CORREDORA_DUPLICADO, FiltrosCorredoras, FiltrosUsuarios,
    FormularioCambioUsuario, FormularioCorredora, FormularioUsuario,
)
from .models import CalificacionTributaria, Corredora, Usuario

logger = logging.getLogger(__name__)

ORIGEN = auditoria.ORIGEN_ADMINISTRACION

AVISOS_USUARIOS = {
    "creado": "Usuario creado. Se envió el correo para definir la contraseña.",
    "creado_sin_correo": (
        "Usuario creado, pero no se pudo enviar el correo para definir la contraseña. "
        "Use «Restablecer clave» para reenviarlo."
    ),
    "editado": "Rol y corredora actualizados.",
    "sin_cambios": "No había cambios que guardar.",
    "bloquear": "Usuario bloqueado.",
    "desbloquear": "Usuario desbloqueado.",
    "desactivar": "Usuario desactivado.",
    "reactivar": "Usuario reactivado.",
    "restablecer": "Se envió el correo para restablecer la contraseña.",
}
ERRORES_USUARIOS = {
    "auditoria": auditoria.MENSAJE_ERROR_AUDITORIA,
    "propio": "No puede bloquearse ni desactivarse a sí mismo.",
    "supabase_config": supabase_auth.MENSAJE_SIN_CONFIGURAR,
    "supabase": supabase_auth.MENSAJE_FALLO,
}
AVISOS_CORREDORAS = {
    "creada": "Corredora registrada.",
    "editada": "Corredora actualizada.",
    "eliminada": "Corredora eliminada.",
}
MENSAJE_USUARIO_DUPLICADO = "Ya existe un usuario con este RUT o correo. No se guardó nada."
MENSAJE_CORREDORA_EN_USO = (
    "No se puede eliminar: la corredora tiene usuarios, calificaciones, cargas o reportes asociados."
)


def foto_usuario(usuario):
    return {
        "usuario_id": usuario.pk,
        "nombre": usuario.nombre,
        "rut": usuario.rut,
        "email": usuario.email,
        "rol": usuario.rol,
        "corredora_id": usuario.corredora_id,
        "is_active": usuario.is_active,
        "bloqueado": usuario.bloqueado,
    }


def foto_corredora(corredora):
    return {
        "corredora_id": corredora.pk,
        "rut": corredora.rut,
        "razon_social": corredora.razon_social,
        "mercado": corredora.mercado,
    }


def _con_parametro(nombre_url, clave, valor):
    return redirect(f"{reverse(nombre_url)}?{clave}={valor}")


# ---------------------------------------------------------------- Usuarios


@require_safe
def usuarios(request):
    formulario = FiltrosUsuarios(request.GET)
    registros = []
    if formulario.is_valid():
        registros = list(
            formulario.filtrar(Usuario.objects.select_related("corredora")).order_by("nombre", "pk")
        )
    return render(request, "portal/usuarios.html", {
        "formulario": formulario,
        "registros": registros,
        "aviso": AVISOS_USUARIOS.get(request.GET.get("aviso")),
        "error": ERRORES_USUARIOS.get(request.GET.get("error")),
    })


def _url_definir_clave(request):
    # El host ya fue validado contra DJANGO_ALLOWED_HOSTS.
    return request.build_absolute_uri(reverse("definir_clave"))


@require_http_methods(["GET", "HEAD", "POST"])
def usuario_nuevo(request):
    admin = request.usuario
    formulario = FormularioUsuario(request.POST if request.method == "POST" else None)
    if request.method == "POST" and formulario.is_valid():
        datos = formulario.cleaned_data
        try:
            auth_id = supabase_auth.crear_usuario_auth(datos["email"], datos["nombre"])
        except supabase_auth.ErrorSupabaseAuth as error:
            formulario.add_error(None, str(error))
        else:
            if _guardar_alta(formulario, auth_id, admin):
                try:
                    supabase_auth.enviar_recuperacion(datos["email"], _url_definir_clave(request))
                except supabase_auth.ErrorSupabaseAuth:
                    return _con_parametro("usuarios", "aviso", "creado_sin_correo")
                return _con_parametro("usuarios", "aviso", "creado")
    return render(request, "portal/admin_formulario.html", {
        "formulario": formulario,
        "titulo": "Nuevo usuario",
        "subtitulo": "La cuenta se crea en Supabase Auth y el usuario recibe un correo para definir su contraseña.",
        "volver": "usuarios",
    })


def _guardar_alta(formulario, auth_id, admin):
    """Guarda el perfil y el evento ALTA_USUARIO. Si falla, borra la cuenta
    recién creada en Supabase Auth (compensación) y devuelve False."""
    try:
        with transaction.atomic():
            nuevo = formulario.save(commit=False)
            nuevo.auth_user_id = auth_id
            nuevo.creado_por = admin
            nuevo.actualizado_por = admin
            nuevo.save()
            auditoria.registrar_o_revertir(admin, auditoria.ALTA_USUARIO, ORIGEN, nuevo=foto_usuario(nuevo))
        return True
    except auditoria.ErrorAuditoria as error:
        logger.error("Falló la bitácora al crear usuario: error=%s", auditoria.tipo_error(error))
        formulario.add_error(None, auditoria.MENSAJE_ERROR_AUDITORIA)
    except IntegrityError:
        logger.info("RUT o correo duplicado al crear usuario")
        formulario.add_error(None, MENSAJE_USUARIO_DUPLICADO)
    formulario.instance.pk = None
    try:
        supabase_auth.eliminar_usuario_auth(auth_id)
    except supabase_auth.ErrorSupabaseAuth:
        # Traza conservada: es un error de red de Supabase Auth con mensaje fijo
        # (supabase_auth.MENSAJE_FALLO); no lleva datos tributarios.
        logger.exception("No se pudo eliminar la cuenta huérfana de Supabase Auth: %s", auth_id)
    return False


@require_http_methods(["GET", "HEAD", "POST"])
def usuario_editar(request, pk):
    admin = request.usuario
    usuario = get_object_or_404(Usuario.objects.select_related("corredora"), pk=pk)
    formulario = FormularioCambioUsuario(
        request.POST if request.method == "POST" else None, usuario=usuario, editor=admin,
    )
    if request.method == "POST" and formulario.is_valid():
        rol = formulario.cleaned_data["rol"]
        corredora = formulario.cleaned_data["corredora"]
        if rol == usuario.rol and corredora.pk == usuario.corredora_id:
            return _con_parametro("usuarios", "aviso", "sin_cambios")
        try:
            with transaction.atomic():
                objetivo = Usuario.objects.select_for_update().get(pk=usuario.pk)
                if rol != objetivo.rol:
                    auditoria.registrar_o_revertir(
                        admin, auditoria.CAMBIO_ROL, ORIGEN,
                        anterior={"usuario_id": objetivo.pk, "rol": objetivo.rol},
                        nuevo={"usuario_id": objetivo.pk, "rol": rol},
                    )
                if corredora.pk != objetivo.corredora_id:
                    auditoria.registrar_o_revertir(
                        admin, auditoria.CAMBIO_CORREDORA, ORIGEN,
                        anterior={"usuario_id": objetivo.pk, "corredora_id": objetivo.corredora_id},
                        nuevo={"usuario_id": objetivo.pk, "corredora_id": corredora.pk},
                    )
                objetivo.rol = rol
                objetivo.corredora = corredora
                objetivo.actualizado_por = admin
                objetivo.save(update_fields=["rol", "corredora", "actualizado_por", "actualizado_en"])
        except auditoria.ErrorAuditoria as error:
            logger.error("Falló la bitácora al editar usuario id=%s: error=%s", usuario.pk, auditoria.tipo_error(error))
            formulario.add_error(None, auditoria.MENSAJE_ERROR_AUDITORIA)
        else:
            return _con_parametro("usuarios", "aviso", "editado")
    return render(request, "portal/admin_formulario.html", {
        "formulario": formulario,
        "titulo": f"Editar usuario: {usuario.nombre}",
        "subtitulo": f"RUT {usuario.rut} · {usuario.email}. El cambio rige desde la siguiente solicitud del usuario.",
        "volver": "usuarios",
    })


def _bloquear(usuario):
    usuario.bloqueado = True
    return ["bloqueado"]


def _desbloquear(usuario):
    usuario.bloqueado = False
    usuario.bloqueado_hasta = None
    usuario.intentos_fallidos = 0
    return ["bloqueado", "bloqueado_hasta", "intentos_fallidos"]


def _desactivar(usuario):
    usuario.is_active = False
    return ["is_active"]


def _reactivar(usuario):
    usuario.is_active = True
    usuario.intentos_fallidos = 0
    usuario.bloqueado_hasta = None
    return ["is_active", "intentos_fallidos", "bloqueado_hasta"]


# accion de la URL -> (acción de bitácora, cambio local o None, prohibida sobre uno mismo)
ACCIONES_USUARIO = {
    "bloquear": (auditoria.BLOQUEO, _bloquear, True),
    "desbloquear": (auditoria.DESBLOQUEO, _desbloquear, False),
    "desactivar": (auditoria.DESACTIVACION, _desactivar, True),
    "reactivar": (auditoria.REACTIVACION, _reactivar, False),
    "restablecer": (auditoria.RESTABLECER_CLAVE, None, False),
}


@require_POST
def usuario_accion(request, pk, accion):
    if accion not in ACCIONES_USUARIO:
        raise Http404
    admin = request.usuario
    accion_bitacora, cambiar, prohibida_propia = ACCIONES_USUARIO[accion]
    get_object_or_404(Usuario, pk=pk)
    if prohibida_propia and pk == admin.pk:
        return _con_parametro("usuarios", "error", "propio")
    try:
        with transaction.atomic():
            usuario = Usuario.objects.select_for_update().get(pk=pk)
            anterior = foto_usuario(usuario)
            if cambiar is not None:
                campos = cambiar(usuario)
                usuario.actualizado_por = admin
                usuario.save(update_fields=[*campos, "actualizado_por", "actualizado_en"])
            auditoria.registrar_o_revertir(
                admin, accion_bitacora, ORIGEN, anterior=anterior, nuevo=foto_usuario(usuario),
            )
            if accion == "restablecer":
                # Última operación: si Supabase falla, se revierte el evento.
                supabase_auth.enviar_recuperacion(usuario.email, _url_definir_clave(request))
    except auditoria.ErrorAuditoria as error:
        logger.error(
            "Falló la bitácora en la acción %s sobre usuario id=%s: error=%s", accion, pk, auditoria.tipo_error(error),
        )
        return _con_parametro("usuarios", "error", "auditoria")
    except supabase_auth.ErrorSupabaseAuth as error:
        codigo = "supabase_config" if str(error) == supabase_auth.MENSAJE_SIN_CONFIGURAR else "supabase"
        return _con_parametro("usuarios", "error", codigo)
    return _con_parametro("usuarios", "aviso", accion)


# -------------------------------------------------------------- Corredoras


def _conteo_por_corredora(registros):
    return dict(registros.values("corredora").annotate(total=Count("pk")).values_list("corredora", "total"))


@require_safe
def corredoras(request):
    formulario = FiltrosCorredoras(request.GET)
    registros = []
    if formulario.is_valid():
        registros = list(
            formulario.filtrar(Corredora.objects.annotate(total_usuarios=Count("usuarios")))
            .order_by("razon_social", "pk")
        )
        version_bolsa = CalificacionTributaria.objects.filter(
            origen="BOLSA",
            corredora=OuterRef("corredora"),
            ejercicio=OuterRef("ejercicio"),
            mercado=OuterRef("mercado"),
            instrumento=OuterRef("instrumento"),
            secuencia=OuterRef("secuencia"),
        )
        propias = CalificacionTributaria.objects.filter(origen="CORREDOR")
        conteo_propias = _conteo_por_corredora(propias)
        conteo_priorizadas = _conteo_por_corredora(propias.filter(Exists(version_bolsa)))
        conteo_total = _conteo_por_corredora(CalificacionTributaria.objects.all())
        for corredora in registros:
            corredora.propias = conteo_propias.get(corredora.pk, 0)
            corredora.priorizadas = conteo_priorizadas.get(corredora.pk, 0)
            corredora.total_calificaciones = conteo_total.get(corredora.pk, 0)
    return render(request, "portal/corredoras.html", {
        "formulario": formulario,
        "registros": registros,
        "aviso": AVISOS_CORREDORAS.get(request.GET.get("aviso")),
    })


def _formulario_corredora(request, corredora, titulo, aviso):
    admin = request.usuario
    anterior = foto_corredora(corredora) if corredora.pk else None
    formulario = FormularioCorredora(request.POST if request.method == "POST" else None, instance=corredora)
    if request.method == "POST" and formulario.is_valid():
        nueva = corredora.pk is None
        try:
            with transaction.atomic():
                guardada = formulario.save(commit=False)
                if nueva:
                    guardada.creado_por = admin
                guardada.actualizado_por = admin
                guardada.save()
                auditoria.registrar_o_revertir(
                    admin, auditoria.ALTA_CORREDORA if nueva else auditoria.MODIFICAR_CORREDORA, ORIGEN,
                    anterior=anterior, nuevo=foto_corredora(guardada),
                )
        except auditoria.ErrorAuditoria as error:
            logger.error("Falló la bitácora al guardar corredora: error=%s", auditoria.tipo_error(error))
            formulario.add_error(None, auditoria.MENSAJE_ERROR_AUDITORIA)
        except IntegrityError:
            formulario.add_error("rut", MENSAJE_RUT_CORREDORA_DUPLICADO)
        else:
            return _con_parametro("corredoras", "aviso", aviso)
        if nueva:
            corredora.pk = None
    return render(request, "portal/admin_formulario.html", {
        "formulario": formulario,
        "titulo": titulo,
        "subtitulo": "El RUT se valida y se guarda sin puntos (ej.: 76123456-7).",
        "volver": "corredoras",
    })


@require_http_methods(["GET", "HEAD", "POST"])
def corredora_nueva(request):
    return _formulario_corredora(request, Corredora(), "Nueva corredora", "creada")


@require_http_methods(["GET", "HEAD", "POST"])
def corredora_editar(request, pk):
    corredora = get_object_or_404(Corredora, pk=pk)
    return _formulario_corredora(request, corredora, f"Editar corredora: {corredora.razon_social}", "editada")


@require_http_methods(["GET", "HEAD", "POST"])
def corredora_eliminar(request, pk):
    corredora = get_object_or_404(Corredora, pk=pk)
    error = None
    if request.method == "POST":
        try:
            with transaction.atomic():
                auditoria.registrar_o_revertir(
                    request.usuario, auditoria.ELIMINAR_CORREDORA, ORIGEN, anterior=foto_corredora(corredora),
                )
                corredora.delete()
        except ProtectedError:
            error = MENSAJE_CORREDORA_EN_USO
        except auditoria.ErrorAuditoria as error:
            logger.error("Falló la bitácora al eliminar corredora id=%s: error=%s", pk, auditoria.tipo_error(error))
            error = auditoria.MENSAJE_ERROR_AUDITORIA
        else:
            return _con_parametro("corredoras", "aviso", "eliminada")
    return render(request, "portal/corredora_eliminar.html", {"corredora": corredora, "error": error})

import json
import logging
import os
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.db import transaction
from django.db.models import F
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import auditoria
from .models import Usuario
from .permisos import marcar_sesion_iniciada

logger = logging.getLogger(__name__)

# RF-04 / D-13: bloqueo temporal tras intentos fallidos consecutivos.
MAX_INTENTOS = 5
DURACION_BLOQUEO = timedelta(minutes=15)
MENSAJE_BLOQUEADA = "Cuenta bloqueada, intente más tarde"


# Pregunta a Supabase Auth si el correo y la contraseña son correctos.
# Devuelve el id del usuario, o None si no son válidos.
def validar_en_supabase(correo, contrasena):
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    clave = os.environ.get("SUPABASE_KEY", "")
    if not url or not clave:
        logger.error("Faltan las variables SUPABASE_URL o SUPABASE_KEY")
        return None

    datos = json.dumps({"email": correo, "password": contrasena}).encode()
    peticion = Request(
        url + "/auth/v1/token?grant_type=password",
        data=datos,
        headers={"apikey": clave, "Content-Type": "application/json"},
    )
    try:
        with urlopen(peticion, timeout=10) as respuesta:
            return json.load(respuesta)["user"]["id"]
    except HTTPError as error:
        logger.info("Supabase rechazó el ingreso, código: %s", error.code)
    except URLError as error:
        logger.error("No se pudo conectar con Supabase: %s", error.reason)
    return None


def registrar_intento_fallido(perfil):
    """Suma un intento fallido al perfil. Al llegar a MAX_INTENTOS bloquea la
    cuenta por DURACION_BLOQUEO, reinicia el contador y deja el evento en la
    bitácora (origen Seguridad). Devuelve True si la cuenta quedó bloqueada."""
    with transaction.atomic():
        Usuario.objects.filter(pk=perfil.pk).update(intentos_fallidos=F("intentos_fallidos") + 1)
        perfil = Usuario.objects.select_for_update().get(pk=perfil.pk)
        if perfil.intentos_fallidos < MAX_INTENTOS:
            return False
        ahora = timezone.now()
        perfil.bloqueado_hasta = ahora + DURACION_BLOQUEO
        perfil.intentos_fallidos = 0
        perfil.save(update_fields=["bloqueado_hasta", "intentos_fallidos"])
        try:
            # Punto de guardado propio: si la bitácora falla, el bloqueo se mantiene.
            with transaction.atomic():
                auditoria.registrar_evento(
                    perfil, auditoria.BLOQUEO, auditoria.ORIGEN_SEGURIDAD,
                    nuevo={
                        "usuario_id": perfil.pk,
                        "motivo": f"{MAX_INTENTOS} intentos fallidos consecutivos",
                        "bloqueado_hasta": perfil.bloqueado_hasta.isoformat(),
                    },
                )
        except Exception:
            logger.exception("No se pudo registrar en la bitácora el bloqueo automático: usuario_id=%s", perfil.pk)
    logger.warning("Cuenta bloqueada por intentos fallidos: usuario_id=%s", perfil.pk)
    return True


def _cuenta_bloqueada(request):
    return render(request, "portal/acceso.html", {"mensaje": MENSAJE_BLOQUEADA})


@require_POST
def ingresar(request):
    correo = request.POST.get("correo", "").strip()
    contrasena = request.POST.get("contrasena", "")
    rol = request.POST.get("rol", "")

    # Los intentos se cuentan por el correo del perfil. Una cuenta bloqueada
    # (manual o temporal) no entra aunque la contraseña sea correcta.
    perfil = Usuario.objects.filter(email__iexact=correo).first() if correo else None
    if perfil is not None and perfil.esta_bloqueado():
        logger.info("Ingreso rechazado por cuenta bloqueada: usuario_id=%s", perfil.pk)
        return _cuenta_bloqueada(request)

    auth_id = validar_en_supabase(correo, contrasena)
    usuario = None
    if auth_id:
        usuario = Usuario.objects.filter(auth_user_id=auth_id, is_active=True).first()
    elif perfil is not None and registrar_intento_fallido(perfil):
        return _cuenta_bloqueada(request)

    if usuario is None:
        return redirect(reverse("acceso") + "?error=credenciales")
    if usuario.esta_bloqueado():
        return _cuenta_bloqueada(request)
    if usuario.rol != rol:
        # El rol elegido debe coincidir con el guardado en la base de datos (RF-02)
        logger.info("Ingreso rechazado por perfil: usuario_id=%s rol_elegido=%s", usuario.id, rol)
        return redirect(reverse("acceso") + "?error=perfil")

    if usuario.intentos_fallidos or usuario.bloqueado_hasta:
        Usuario.objects.filter(pk=usuario.pk).update(intentos_fallidos=0, bloqueado_hasta=None)
    request.session.flush()
    request.session["usuario_id"] = usuario.id
    request.session["rol"] = usuario.rol
    logger.info("Ingreso correcto: usuario_id=%s rol=%s", usuario.id, usuario.rol)
    respuesta = redirect("inicio")
    marcar_sesion_iniciada(respuesta)
    return respuesta

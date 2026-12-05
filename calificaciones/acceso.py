import json
import logging
import os
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Replace, Upper
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import auditoria
from .models import Usuario
from .permisos import marcar_sesion_iniciada
from .validadores import normalizar_rut

logger = logging.getLogger(__name__)

# RF-04 / D-13: bloqueo temporal tras intentos fallidos consecutivos.
MAX_INTENTOS = 5
DURACION_BLOQUEO = timedelta(minutes=15)
MENSAJE_BLOQUEADA = "Cuenta bloqueada, intente más tarde"
# HU-08: se ingresa con RUT (con o sin puntos). Nombre del campo del formulario.
CAMPO_ACCESO = "rut"
# Decisión del líder: también se puede ingresar con el correo de la cuenta.
CAMPO_CORREO = "correo"


def perfil_por_rut(texto):
    """Usuario activo con ese RUT, o None si el RUT es inválido o no existe.

    Compara sin puntos ni guion y sin distinguir la K, así encuentra el RUT
    aunque se haya guardado con otro formato."""
    try:
        rut = normalizar_rut(texto)
    except ValidationError:
        return None
    compacto = rut.replace("-", "")
    return (
        Usuario.objects.filter(is_active=True)
        .annotate(rut_compacto=Replace(Replace(Upper("rut"), Value("."), Value("")), Value("-"), Value("")))
        .filter(rut_compacto=compacto)
        .first()
    )


def perfil_por_correo(texto):
    """Usuario activo con ese correo (sin distinguir mayúsculas), o None."""
    correo = (texto or "").strip()
    if not correo or "@" not in correo:
        return None
    return Usuario.objects.filter(is_active=True, email__iexact=correo).first()


def perfil_para_ingreso(rut, correo):
    """Perfil que intenta ingresar con su RUT o su correo (basta uno).

    Si se escriben los dos manda el RUT (el identificador del informe,
    HU-08): así un correo que el navegador autocompletó de otra cuenta no
    impide ingresar. La contraseña se valida siempre con el correo del
    perfil encontrado."""
    rut = (rut or "").strip()
    if rut:
        return perfil_por_rut(rut)
    return perfil_por_correo(correo)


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
        except Exception as error:
            logger.error(
                "No se pudo registrar en la bitácora el bloqueo automático: usuario_id=%s error=%s",
                perfil.pk, auditoria.tipo_error(error),
            )
    logger.warning("Cuenta bloqueada por intentos fallidos: usuario_id=%s", perfil.pk)
    return True


def _cuenta_bloqueada(request):
    return render(request, "portal/acceso.html", {"mensaje": MENSAJE_BLOQUEADA})


@require_POST
def ingresar(request):
    """Ingreso con RUT o correo y contraseña (HU-08, image1e). El RUT o el
    correo identifican al perfil y su correo se usa para validar la
    contraseña en Supabase Auth. El
    rol sale del perfil guardado (no se elige al ingresar). Un RUT
    inválido o inexistente da el mismo "Credenciales inválidas" que una
    contraseña incorrecta (no se revela cuál falló)."""
    contrasena = request.POST.get("contrasena", "")

    # Los intentos se cuentan por el perfil del RUT. Una cuenta bloqueada
    # (manual o temporal) no entra aunque la contraseña sea correcta.
    perfil = perfil_para_ingreso(request.POST.get(CAMPO_ACCESO, ""), request.POST.get(CAMPO_CORREO, ""))
    if perfil is None:
        logger.info("Ingreso rechazado: RUT o correo inválido o sin perfil activo")
        return redirect(reverse("acceso") + "?error=credenciales")
    if perfil.esta_bloqueado():
        logger.info("Ingreso rechazado por cuenta bloqueada: usuario_id=%s", perfil.pk)
        return _cuenta_bloqueada(request)

    auth_id = validar_en_supabase(perfil.email, contrasena)
    usuario = None
    if auth_id and str(auth_id) == str(perfil.auth_user_id):
        usuario = perfil
    elif registrar_intento_fallido(perfil):
        return _cuenta_bloqueada(request)

    if usuario is None:
        return redirect(reverse("acceso") + "?error=credenciales")
    if usuario.esta_bloqueado():
        return _cuenta_bloqueada(request)

    if usuario.intentos_fallidos or usuario.bloqueado_hasta:
        Usuario.objects.filter(pk=usuario.pk).update(intentos_fallidos=0, bloqueado_hasta=None)
    request.session.flush()
    request.session["usuario_id"] = usuario.id
    request.session["rol"] = usuario.rol
    logger.info("Ingreso correcto: usuario_id=%s rol=%s", usuario.id, usuario.rol)
    respuesta = redirect("inicio")
    marcar_sesion_iniciada(respuesta)
    return respuesta

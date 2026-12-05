import json
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from .models import Usuario
from .permisos import marcar_sesion_iniciada

logger = logging.getLogger(__name__)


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


@require_POST
def ingresar(request):
    correo = request.POST.get("correo", "").strip()
    contrasena = request.POST.get("contrasena", "")
    rol = request.POST.get("rol", "")

    auth_id = validar_en_supabase(correo, contrasena)
    usuario = None
    if auth_id:
        usuario = Usuario.objects.filter(auth_user_id=auth_id, is_active=True).first()

    if usuario is None:
        return redirect(reverse("acceso") + "?error=credenciales")
    if usuario.rol != rol:
        # El rol elegido debe coincidir con el guardado en la base de datos (RF-02)
        logger.info("Ingreso rechazado por perfil: usuario_id=%s rol_elegido=%s", usuario.id, rol)
        return redirect(reverse("acceso") + "?error=perfil")

    request.session.flush()
    request.session["usuario_id"] = usuario.id
    request.session["rol"] = usuario.rol
    logger.info("Ingreso correcto: usuario_id=%s rol=%s", usuario.id, usuario.rol)
    respuesta = redirect("inicio")
    marcar_sesion_iniciada(respuesta)
    return respuesta

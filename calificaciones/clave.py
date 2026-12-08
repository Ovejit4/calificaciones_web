"""Pantalla donde el usuario define su contraseña desde el correo de Supabase.

El enlace del correo llega con un token temporal en el fragmento de la URL
(#access_token=...), que el navegador no envía al servidor: clave.js lo pasa a
un campo oculto del formulario. NUAM no guarda la contraseña ni el token.
"""
import json
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

logger = logging.getLogger(__name__)

LARGO_MINIMO = 8
MENSAJE_ENLACE = "El enlace no es válido o ya venció. Pide al administrador que te envíe uno nuevo."
MENSAJE_CORTA = f"La contraseña debe tener al menos {LARGO_MINIMO} caracteres."
MENSAJE_DISTINTAS = "Las contraseñas no coinciden."
MENSAJE_RECHAZADA = "Supabase no aceptó la contraseña. Usa una más segura y distinta de la anterior."
MENSAJE_FALLO = "No se pudo guardar la contraseña. Inténtalo nuevamente."


@sensitive_variables("token", "contrasena")
def cambiar_en_supabase(token, contrasena):
    """Cambia la contraseña con el token del enlace. Devuelve None o el mensaje de error."""
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    clave = os.environ.get("SUPABASE_KEY", "")
    if not url or not clave:
        logger.error("Faltan las variables SUPABASE_URL o SUPABASE_KEY")
        return MENSAJE_FALLO
    peticion = Request(
        url + "/auth/v1/user",
        data=json.dumps({"password": contrasena}).encode(),
        method="PUT",
        headers={"apikey": clave, "Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(peticion, timeout=10):
            return None
    except HTTPError as error:
        logger.info("Supabase rechazó el cambio de contraseña, código: %s", error.code)
        if error.code in (401, 403):
            return MENSAJE_ENLACE
        if error.code == 422:
            return MENSAJE_RECHAZADA
    except URLError as error:
        logger.error("No se pudo conectar con Supabase: %s", error.reason)
    except ValueError:
        # Token con caracteres que no pueden ir en una cabecera HTTP.
        return MENSAJE_ENLACE
    return MENSAJE_FALLO


@never_cache
@sensitive_post_parameters("token", "contrasena", "confirmacion")
@require_http_methods(["GET", "HEAD", "POST"])
def definir_clave(request):
    contexto = {"largo_minimo": LARGO_MINIMO, "mensaje_enlace": MENSAJE_ENLACE}
    if request.method == "POST":
        token = request.POST.get("token", "")
        contrasena = request.POST.get("contrasena", "")
        if not token:
            mensaje = MENSAJE_ENLACE
        elif len(contrasena) < LARGO_MINIMO:
            mensaje = MENSAJE_CORTA
        elif contrasena != request.POST.get("confirmacion", ""):
            mensaje = MENSAJE_DISTINTAS
        else:
            mensaje = cambiar_en_supabase(token, contrasena)
            if mensaje is None:
                return redirect(reverse("acceso") + "?aviso=clave")
        contexto.update(mensaje=mensaje, token=token)
    return render(request, "portal/definir_clave.html", contexto)

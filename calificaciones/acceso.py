import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from .models import Usuario


# Pregunta a Supabase Auth si el correo y la contraseña son correctos.
# Devuelve el id del usuario, o None si no son válidos.
def validar_en_supabase(correo, contrasena):
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    clave = os.environ.get("SUPABASE_KEY", "")
    if not url or not clave:
        print("Faltan las variables SUPABASE_URL o SUPABASE_KEY")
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
        print("Supabase rechazó el ingreso, código:", error.code)
    except URLError as error:
        print("No se pudo conectar con Supabase:", error.reason)
    return None


@require_POST
def ingresar(request):
    correo = request.POST.get("correo", "").strip()
    contrasena = request.POST.get("contrasena", "")
    rol = request.POST.get("rol", "")

    auth_id = validar_en_supabase(correo, contrasena)
    usuario = None
    if auth_id:
        # El rol elegido debe coincidir con el guardado en la base de datos
        usuario = Usuario.objects.filter(
            auth_user_id=auth_id, rol=rol, is_active=True
        ).first()

    if usuario is None:
        # Vuelve a la pantalla de acceso mostrando el error
        pagina = urlsplit(request.META.get("HTTP_REFERER", "")).path
        pagina = "/" + pagina.lstrip("/")
        return redirect(pagina + "?error=1")

    request.session.flush()
    request.session["usuario_id"] = usuario.id
    request.session["rol"] = usuario.rol
    return redirect("inicio")
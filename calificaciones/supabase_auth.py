"""Admin API de Supabase Auth para la administración de usuarios (RF-51).

Variables de entorno:
- SUPABASE_URL: URL del proyecto.
- SUPABASE_SERVICE_KEY: clave de servicio (obligatoria; la clave anónima no
  tiene permisos de administración).

Sin SUPABASE_SERVICE_KEY se lanza ErrorSupabaseAuth con un mensaje claro y la
vista no guarda nada.
"""
import json
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

MENSAJE_SIN_CONFIGURAR = (
    "La administración de cuentas no está configurada (faltan SUPABASE_URL o "
    "SUPABASE_SERVICE_KEY). No se guardó nada."
)
MENSAJE_FALLO = "Supabase Auth no pudo completar la operación. No se guardó nada."
MENSAJE_CORREO_REGISTRADO = "El correo ya está registrado en Supabase Auth. No se guardó nada."


class ErrorSupabaseAuth(Exception):
    """La operación en Supabase Auth no se pudo realizar."""


def _configuracion():
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    clave = os.environ.get("SUPABASE_SERVICE_KEY", "")
    if not url or not clave:
        logger.error("Administración de cuentas sin SUPABASE_URL o SUPABASE_SERVICE_KEY")
        raise ErrorSupabaseAuth(MENSAJE_SIN_CONFIGURAR)
    return url, clave


def _llamar(metodo, ruta, datos=None):
    url, clave = _configuracion()
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    peticion = Request(
        url + ruta,
        data=cuerpo,
        method=metodo,
        headers={
            "apikey": clave,
            "Authorization": f"Bearer {clave}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(peticion, timeout=10) as respuesta:
            contenido = respuesta.read()
    except HTTPError as error:
        logger.error("Supabase Auth rechazó %s %s, código: %s", metodo, ruta.split("?")[0], error.code)
        if error.code == 422 and ruta == "/auth/v1/admin/users":
            raise ErrorSupabaseAuth(MENSAJE_CORREO_REGISTRADO) from error
        raise ErrorSupabaseAuth(MENSAJE_FALLO) from error
    except URLError as error:
        logger.error("No se pudo conectar con Supabase Auth: %s", error.reason)
        raise ErrorSupabaseAuth(MENSAJE_FALLO) from error
    if not contenido:
        return {}
    try:
        return json.loads(contenido)
    except ValueError as error:
        raise ErrorSupabaseAuth(MENSAJE_FALLO) from error


def crear_usuario_auth(correo, nombre):
    """Crea la cuenta en Supabase Auth (correo confirmado, sin contraseña:
    el usuario la define con el correo de recuperación). Devuelve el id."""
    datos = _llamar("POST", "/auth/v1/admin/users", {
        "email": correo,
        "email_confirm": True,
        "user_metadata": {"nombre": nombre},
    })
    auth_id = datos.get("id")
    if not auth_id:
        raise ErrorSupabaseAuth(MENSAJE_FALLO)
    return auth_id


def eliminar_usuario_auth(auth_id):
    """Compensación: borra la cuenta creada si el perfil local no se guardó."""
    _llamar("DELETE", f"/auth/v1/admin/users/{quote(str(auth_id))}")


def enviar_recuperacion(correo, volver_a):
    """Envía el correo para definir o restablecer la contraseña.

    volver_a es la pantalla de NUAM que abre el enlace del correo. Debe estar
    en las Redirect URLs del proyecto; si no, Supabase usa la Site URL."""
    _llamar("POST", "/auth/v1/recover?" + urlencode({"redirect_to": volver_a}), {"email": correo})

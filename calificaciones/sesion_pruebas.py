"""Ayudas para las pruebas que necesitan un usuario con sesión iniciada."""
import uuid

from django.conf import settings

from .models import Corredora, Usuario
from .permisos import COOKIE_SESION_INICIADA


def crear_usuario(rol="ADMIN", **campos):
    numero = Usuario.objects.count() + 1
    corredora, _ = Corredora.objects.get_or_create(
        rut="76000000-0", defaults={"razon_social": "Corredora de Prueba", "mercado": "Santiago"},
    )
    datos = {
        "auth_user_id": uuid.uuid4(),
        "rut": f"1000000{numero}-K",
        "nombre": f"Usuario {rol.title()} {numero}",
        "email": f"usuario{numero}@prueba.cl",
        "rol": rol,
        "corredora": corredora,
    }
    datos.update(campos)
    return Usuario.objects.create(**datos)


def iniciar_sesion(client, usuario):
    """Escribe la sesión directamente, sin pasar por Supabase."""
    sesion = client.session
    sesion["usuario_id"] = usuario.id
    sesion["rol"] = usuario.rol
    sesion.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = sesion.session_key
    client.cookies[COOKIE_SESION_INICIADA] = "1"
    return usuario

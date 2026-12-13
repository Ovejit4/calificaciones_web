import os
import warnings
from decimal import Decimal
from importlib.util import find_spec
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def cargar_env(ruta):
    """Carga variables CLAVE=valor de un archivo .env local (ignorado por git).

    No reemplaza variables que ya existan en el entorno, así en un servidor
    mandan las variables configuradas allí.
    """
    if not ruta.is_file():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip("\"'"))


# Las pruebas no leen el .env: así nunca tocan la base de Supabase.
if os.environ.get("DJANGO_SIN_ENV") != "1":
    import sys

    if "test" not in sys.argv[1:2]:
        cargar_env(BASE_DIR / ".env")

DEBUG = os.environ.get("DJANGO_DEBUG") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or ("django-insecure-local-preview" if DEBUG else "")
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]

ROOT_URLCONF = "calificaciones_web.urls"
WSGI_APPLICATION = "calificaciones_web.wsgi.application"
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "cargas",
    "portal",
    "calificaciones",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # E1: WhiteNoise sirve /static/ en producción (va justo después de
    # SecurityMiddleware y antes de RequiereSesion, que nunca ve los estáticos).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    # X-Frame-Options: DENY (clickjacking, OWASP A05)
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Exige sesión válida y revisa la matriz de privilegios (RF-07, RF-09, RF-14)
    "calificaciones.permisos.RequiereSesion",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "calificaciones.permisos.sesion",
    ]},
}]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}
if os.environ.get("POSTGRES_HOST"):
    DATABASES["default"] = {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ["POSTGRES_HOST"],
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "NAME": os.environ.get("POSTGRES_DB", "postgres"),
        "USER": os.environ.get("POSTGRES_USER", ""),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "OPTIONS": {"sslmode": "require"},
    }

LANGUAGE_CODE = "es-cl"
TIME_ZONE = "America/Santiago"
STATIC_URL = "/static/"
# E1: destino de "collectstatic --noinput" (ignorado por git). En Vercel no se
# ejecuta collectstatic: WHITENOISE_USE_FINDERS hace que WhiteNoise sirva los
# archivos directo desde las carpetas static/ de las apps. Se mantiene el
# almacenamiento por defecto (sin manifiesto): uno con manifiesto exigiría
# collectstatic en cada despliegue y {% static %} fallaría sin él.
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = True
# Sin collectstatic la carpeta staticfiles/ no existe y WhiteNoise avisaría en
# cada arranque; con WHITENOISE_USE_FINDERS ese aviso no indica un problema.
warnings.filterwarnings("ignore", message=r"No directory at: .*staticfiles")
if find_spec("whitenoise") is None:
    # WhiteNoise es obligatorio (requirements.txt). Fuera de desarrollo se
    # falla al arrancar: sin él los estáticos responderían 404. En desarrollo
    # se omite con un aviso para no romper runserver ni las pruebas en un
    # equipo que aún no reinstaló las dependencias (runserver sirve /static/).
    if not DEBUG:
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured("Falta whitenoise: instale las dependencias de requirements.txt.")
    warnings.warn("whitenoise no está instalado: se omite WhiteNoiseMiddleware (solo desarrollo).", stacklevel=1)
    MIDDLEWARE.remove("whitenoise.middleware.WhiteNoiseMiddleware")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# Sesiones en la base de datos para poder invalidarlas en el servidor (RF-06, PS-02)
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_AGE = 900  # 15 minutos
SESSION_SAVE_EVERY_REQUEST = True  # el tiempo se reinicia con cada visita
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
# Fuera de desarrollo las cookies solo viajan por HTTPS (RNF-02, RNF-08)
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

# Cabeceras de seguridad (OWASP A05). SecurityMiddleware y
# XFrameOptionsMiddleware las agregan a cada respuesta.
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
if not DEBUG:
    # Vercel termina TLS en su proxy y llama a Django por HTTP con la cabecera
    # X-Forwarded-Proto: https. Sin SECURE_PROXY_SSL_HEADER, SSL_REDIRECT
    # redirigiría cada solicitud (también la del cron) en un ciclo infinito.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000  # 1 año
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

# security.W021 (SECURE_HSTS_PRELOAD) no aplica: el sitio vive en un
# subdominio de vercel.app, que no es nuestro y no se puede inscribir en la
# lista de precarga de los navegadores (y la inscripción es casi irreversible).
SILENCED_SYSTEM_CHECKS = ["security.W021"]

# Alertas por variación de factores (RF-47, D-10 resuelta por el líder): se
# alerta cuando la desviación respecto del ejercicio anterior supera el 50 %.
ALERTA_UMBRAL_DESVIACION = Decimal(os.environ.get("ALERTA_UMBRAL_DESVIACION", "0.50"))

# Correo para avisar al Analista de nuevas alertas (RF-48). Sin EMAIL_HOST el
# correo no está configurado: en desarrollo se muestra en la consola y fuera
# de desarrollo solo se registra en el log.
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "no-responder@nuam.local")
EMAIL_TIMEOUT = 10
if DEBUG and not EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Log de la aplicación (informe 6.3 y 6.4: "log de errores sin datos sensibles").
# Todo sale por consola; en Vercel queda en Runtime Logs del proyecto.
# Regla: los mensajes usan IDs (usuario_id, archivo_id), nunca contraseñas,
# correos, RUT ni valores tributarios.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {"consola": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "loggers": {
        "calificaciones": {"handlers": ["consola"], "level": "INFO", "propagate": False},
        "cargas": {"handlers": ["consola"], "level": "INFO", "propagate": False},
        "portal": {"handlers": ["consola"], "level": "INFO", "propagate": False},
        # Errores 500 y fallos de seguridad de Django (CSRF, host no permitido),
        # que con DEBUG=False Django no muestra por consola si no se configuran.
        "django.request": {"handlers": ["consola"], "level": "ERROR", "propagate": False},
        "django.security": {"handlers": ["consola"], "level": "WARNING", "propagate": False},
    },
}

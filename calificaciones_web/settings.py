import os
from decimal import Decimal
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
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
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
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

# Alertas por variación de factores (RF-47). Umbral PROVISIONAL mientras D-10
# siga abierta: 0.10 = 10 % de desviación respecto del ejercicio anterior.
ALERTA_UMBRAL_DESVIACION = Decimal(os.environ.get("ALERTA_UMBRAL_DESVIACION", "0.10"))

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

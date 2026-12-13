"""Bitácora legible (D5, image28): descripción y resumen de cambios por evento.

describir(evento)              -> "Modificar factor 9", "Crear calificación",
                                  "Carga masiva CSV", "Exportar DJ 1949", ...
resumir_cambios(anterior, nuevo) -> "Factor 9: 0,0950 → 0,0980"
    Compara valor_anterior y valor_nuevo y muestra solo los campos que
    cambian (máximo MAX_CAMBIOS; el resto como "+N cambios"). Si falta uno
    de los dos lados (crear, eliminar, eventos sin "antes") queda vacío.
La exportación CSV conserva el JSON completo; esto es solo para mostrar.
"""
from decimal import Decimal, InvalidOperation

from . import auditoria
from .models import (
    ESTADOS_ALERTA, ESTADOS_CALIFICACION, ESTADOS_RESPALDO, ORIGENES_CALIFICACION, ROLES_USUARIO,
    TIPOS_REPORTE, TIPOS_RESPALDO,
)

MAX_CAMBIOS = 3
FLECHA = " → "
SIN_VALOR = "—"
SEPARADOR = "; "

DESCRIPCIONES = {
    auditoria.CREAR: "Crear calificación",
    auditoria.MODIFICAR: "Modificar calificación",
    auditoria.ELIMINAR: "Eliminar calificación",
    auditoria.CARGA_MASIVA: "Carga masiva CSV",
    auditoria.ACCESO_DENEGADO: "Acceso denegado",
    auditoria.CAMBIO_ROL: "Cambio de rol",
    auditoria.ALTA_USUARIO: "Alta de usuario",
    auditoria.CAMBIO_CORREDORA: "Cambio de corredora del usuario",
    auditoria.BLOQUEO: "Bloqueo de usuario",
    auditoria.DESBLOQUEO: "Desbloqueo de usuario",
    auditoria.DESACTIVACION: "Desactivación de usuario",
    auditoria.REACTIVACION: "Reactivación de usuario",
    auditoria.RESTABLECER_CLAVE: "Restablecer contraseña",
    auditoria.ALTA_CORREDORA: "Alta de corredora",
    auditoria.MODIFICAR_CORREDORA: "Modificar corredora",
    auditoria.ELIMINAR_CORREDORA: "Eliminar corredora",
    auditoria.GENERAR_REPORTE: "Exportar reporte",
    auditoria.ALERTA: "Alerta por variación de factores",
    auditoria.VALIDAR_ALERTA: "Resolver alerta",
    auditoria.RESPALDO: "Respaldo correcto",
    auditoria.RESPALDO_FALLIDO: "Respaldo fallido",
    auditoria.RESTAURAR_RESPALDO: "Restaurar respaldo",
}

ETIQUETAS_CAMPO = {
    "corredora_id": "Corredora",
    "ejercicio": "Ejercicio",
    "instrumento": "Instrumento",
    "secuencia": "Secuencia",
    "mercado": "Mercado",
    "origen": "Origen",
    "estado": "Estado",
    "rut_inversionista": "RUT inversionista",
    "archivo_origen_id": "Archivo de carga",
    "propietario_id": "Propietario de la versión privada",
    "rol": "Rol",
    "nombre": "Nombre",
    "email": "Correo",
    "rut": "RUT",
    "razon_social": "Razón social",
    "is_active": "Activo",
    "bloqueado": "Bloqueado",
    "comentario": "Comentario",
}
# Campos que identifican el registro: no son un "cambio".
CAMPOS_IGNORADOS = {"id", "usuario_id", "alerta_id", "reporte_id", "respaldo_id"}

_TEXTOS_CODIGO = {
    "estado": dict(ESTADOS_CALIFICACION + ESTADOS_ALERTA + ESTADOS_RESPALDO),
    "rol": dict(ROLES_USUARIO),
    "origen": dict(ORIGENES_CALIFICACION),
    "tipo": dict(TIPOS_REPORTE + TIPOS_RESPALDO),
}
_DESCRIPCION_RESOLUCION = {"VALIDADA": "Validar alerta", "CORREGIDA": "Corregir alerta"}


def _decimal_cl(texto, minimo, maximo):
    try:
        numero = Decimal(str(texto))
    except (InvalidOperation, ValueError):
        return str(texto)
    if not numero.is_finite():
        return str(texto)
    plano = f"{numero.quantize(Decimal(1).scaleb(-maximo)):f}"
    entero, _, decimales = plano.partition(".")
    decimales = decimales.rstrip("0").ljust(minimo, "0")
    return f"{entero},{decimales}" if decimales else entero


def factor_cl(valor):
    """0.095 -> "0,0950" (coma decimal, entre 4 y 8 decimales)."""
    return _decimal_cl(valor, 4, 8)


def _monto_cl(valor):
    texto = _decimal_cl(valor, 0, 2)
    entero, coma, decimales = texto.partition(",")
    signo = "-" if entero.startswith("-") else ""
    entero = entero.lstrip("-")
    if entero.isdigit():
        entero = f"{int(entero):,}".replace(",", ".")
    return f"{signo}{entero}{coma}{decimales.ljust(2, '0') if decimales else ''}"


def _plano(datos):
    """Aplana una instantánea: factores y montos pasan a "Factor N" / "Monto N"."""
    if not isinstance(datos, dict):
        return {}
    plano = {}
    for clave, valor in datos.items():
        if clave in CAMPOS_IGNORADOS:
            continue
        if clave in ("factores", "montos") and isinstance(valor, dict):
            tipo = "factor" if clave == "factores" else "monto"
            for numero, valor_numero in valor.items():
                plano[(tipo, int(numero))] = valor_numero
        else:
            plano[("campo", clave)] = valor
    return plano


_POSICION_CAMPO = {campo: indice for indice, campo in enumerate(ETIQUETAS_CAMPO)}


def _orden(clave):
    tipo, nombre = clave
    if tipo == "campo":
        return 0, _POSICION_CAMPO.get(nombre, len(_POSICION_CAMPO)), nombre
    return (1 if tipo == "factor" else 2), nombre, ""


def _etiqueta(clave):
    tipo, nombre = clave
    if tipo == "factor":
        return f"Factor {nombre}"
    if tipo == "monto":
        return f"Monto {nombre}"
    return ETIQUETAS_CAMPO.get(nombre, nombre.replace("_", " ").capitalize())


def _valor(clave, valor):
    if valor is None or valor == "":
        return SIN_VALOR
    tipo, nombre = clave
    if tipo == "factor":
        return factor_cl(valor)
    if tipo == "monto":
        return _monto_cl(valor)
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    if isinstance(valor, (dict, list)):
        return "…"
    return _TEXTOS_CODIGO.get(nombre, {}).get(valor, str(valor))


def _diferencias(anterior, nuevo):
    if not isinstance(anterior, dict) or not isinstance(nuevo, dict):
        return []
    antes, despues = _plano(anterior), _plano(nuevo)
    claves = sorted(set(antes) | set(despues), key=_orden)
    # Campos generales que no vienen en uno de los lados no se comparan (no se sabe su valor).
    return [
        clave for clave in claves
        if (clave[0] != "campo" or (clave in antes and clave in despues))
        and antes.get(clave) != despues.get(clave)
    ]


def cambios(anterior, nuevo, maximo=MAX_CAMBIOS):
    """[{"campo": "Factor 9", "anterior": "0,0950", "nuevo": "0,0980"}, ...]
    (textos ya formateados en es-CL). Si hay más de maximo, el último
    elemento es {"campo": "", "anterior": "…", "nuevo": "+N cambios"}."""
    claves = _diferencias(anterior, nuevo)
    antes, despues = _plano(anterior), _plano(nuevo)
    salida = [
        {
            "campo": _etiqueta(clave),
            "anterior": _valor(clave, antes.get(clave)),
            "nuevo": _valor(clave, despues.get(clave)),
        }
        for clave in claves[:maximo]
    ]
    resto = len(claves) - maximo
    if resto > 0:
        salida.append({"campo": "", "anterior": "…", "nuevo": f"+{resto} {'cambio' if resto == 1 else 'cambios'}"})
    return salida


def lista_cambios(anterior, nuevo, maximo=MAX_CAMBIOS):
    """["Factor 9: 0,0950 → 0,0980", ..., "+2 cambios"]."""
    return [
        f"{cambio['campo']}: {cambio['anterior']}{FLECHA}{cambio['nuevo']}" if cambio["campo"] else cambio["nuevo"]
        for cambio in cambios(anterior, nuevo, maximo)
    ]


def resumir_cambios(anterior, nuevo, maximo=MAX_CAMBIOS):
    """Resumen en una línea: "Factor 9: 0,0950 → 0,0980; +1 cambio"."""
    return SEPARADOR.join(lista_cambios(anterior, nuevo, maximo))


def describir(evento):
    """Texto legible de la acción del evento."""
    accion = evento.accion
    nuevo = evento.valor_nuevo if isinstance(evento.valor_nuevo, dict) else {}
    if accion == auditoria.MODIFICAR:
        claves = _diferencias(evento.valor_anterior, evento.valor_nuevo)
        if len(claves) == 1 and claves[0][0] in ("factor", "monto"):
            return f"Modificar {claves[0][0]} {claves[0][1]}"
        if claves and all(tipo == "factor" for tipo, _ in claves):
            return "Modificar factores"
    if accion == auditoria.CREAR and nuevo.get("version_de_bolsa_id"):
        return f"Crear versión del registro Bolsa #{nuevo['version_de_bolsa_id']}"
    if accion == auditoria.GENERAR_REPORTE and nuevo.get("tipo") in _TEXTOS_CODIGO["tipo"]:
        return f"Exportar {_TEXTOS_CODIGO['tipo'][nuevo['tipo']]}"
    if accion == auditoria.VALIDAR_ALERTA and nuevo.get("estado") in _DESCRIPCION_RESOLUCION:
        return _DESCRIPCION_RESOLUCION[nuevo["estado"]]
    if accion in DESCRIPCIONES:
        return DESCRIPCIONES[accion]
    return accion.replace("_", " ").capitalize()


def anotar(evento):
    """Deja en el evento: descripcion (texto), cambios (lista de dicts
    {campo, anterior, nuevo}) y cambios_texto ("Factor 9: 0,0950 → 0,0980")."""
    evento.descripcion = describir(evento)
    evento.cambios = cambios(evento.valor_anterior, evento.valor_nuevo)
    evento.cambios_texto = resumir_cambios(evento.valor_anterior, evento.valor_nuevo)
    return evento

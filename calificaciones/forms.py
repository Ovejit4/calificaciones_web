"""Formularios del mantenedor de calificaciones (RF-15 a RF-18, RF-21, RF-22, RF-25)."""
import re
from decimal import Decimal, InvalidOperation

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from .catalogo_instrumentos import catalogo_de, catalogo_para_formulario, mensaje_instrumento_invalido
from .calculo import DESPLAZAMIENTO_FACTOR, MONTO_MAX, MONTO_MIN, NUMEROS_MONTO, calcular_factores
from .models import CalificacionTributaria, Corredora
from .validadores import FACTOR_MAX, FACTOR_MIN, normalizar_rut, validar_factores

ESTADOS_CALIFICACION = {
    "PENDIENTE": ("Pendiente", ""),
    "EN_REVISION": ("En revisión", "review"),
    "DECLARADO": ("Declarado", "success"),
}

NUMEROS_FACTOR = range(FACTOR_MIN, FACTOR_MAX + 1)
# Roles que escriben factores (decisión del líder; el Corredor solo los ve).
ROLES_FACTORES = frozenset({"ADMIN", "ANALISTA"})
_PATRON_CAMPO_MONTO = re.compile(r"monto_(-?\d+)")
MENSAJE_DUPLICADA = (
    "Ya existe una calificación con la misma corredora, ejercicio, mercado, "
    "instrumento, secuencia y origen."
)


# Texto del proyecto 1: error general cuando falta algún campo obligatorio.
MENSAJE_OBLIGATORIOS = "Debe completar todos los campos obligatorios del formulario"


class AvisoCamposObligatorios:
    """Mezcla para formularios: si algún campo obligatorio quedó vacío, agrega
    además el error general MENSAJE_OBLIGATORIOS (no asociado a un campo).
    Cada campo conserva su propio error "Este campo es obligatorio"."""

    def clean(self):
        datos = super().clean()
        if any(self.has_error(nombre, code="required") for nombre in self.fields):
            self.add_error(None, MENSAJE_OBLIGATORIOS)
        return datos


def texto_estado(estado):
    return ESTADOS_CALIFICACION.get(estado, (estado, ""))[0]


def clase_estado(estado):
    return ESTADOS_CALIFICACION.get(estado, ("", ""))[1]


class FiltrosCalificaciones(forms.Form):
    """Filtros combinables. Las opciones salen de los registros que el
    usuario puede ver, nunca de toda la tabla."""

    ejercicio = forms.ChoiceField(label="Ejercicio", required=False)
    mercado = forms.ChoiceField(label="Mercado", required=False)
    instrumento = forms.CharField(label="Instrumento", required=False, max_length=100)
    origen = forms.ChoiceField(label="Origen", required=False)
    corredora = forms.ChoiceField(label="Corredora", required=False)
    estado = forms.ChoiceField(label="Estado", required=False)

    def __init__(self, datos, registros):
        super().__init__(datos)

        def distintos(campo):
            return sorted(set(registros.values_list(campo, flat=True)))

        origenes = dict(CalificacionTributaria.ORIGENES)
        corredoras = sorted(
            set(registros.values_list("corredora_id", "corredora__razon_social")),
            key=lambda par: par[1],
        )
        # Los tres estados del mantenedor siempre se ofrecen (enlaces del inicio);
        # se agregan los demás que existan en los datos.
        estados = list(ESTADOS_CALIFICACION) + [
            valor for valor in distintos("estado") if valor not in ESTADOS_CALIFICACION
        ]
        self.fields["ejercicio"].choices = [("", "Todos")] + [
            (str(valor), str(valor)) for valor in reversed(distintos("ejercicio"))
        ]
        self.fields["mercado"].choices = [("", "Todos")] + [(valor, valor) for valor in distintos("mercado")]
        self.fields["origen"].choices = [("", "Todos")] + [
            (valor, origenes.get(valor, valor)) for valor in distintos("origen")
        ]
        self.fields["corredora"].choices = [("", "Todas")] + [(str(pk), nombre) for pk, nombre in corredoras]
        self.fields["estado"].choices = [("", "Todos")] + [(valor, texto_estado(valor)) for valor in estados]

    def filtrar(self, registros):
        campos = {
            "ejercicio": "ejercicio", "mercado": "mercado", "instrumento": "instrumento__icontains", "origen": "origen",
            "corredora": "corredora_id", "estado": "estado",
        }
        filtros = {campos[campo]: valor for campo, valor in self.cleaned_data.items() if valor}
        return registros.filter(**filtros)



_PATRON_MILES = re.compile(r"-?\d{1,3}(?:\.\d{3})+")


class CampoDecimalConComa(forms.DecimalField):
    """DecimalField que acepta coma o punto como separador decimal ("0,15" o "0.15").

    Con miles=True (montos) también acepta el punto de miles: "1.250.000" o
    "1.250.000,50". Los puntos se toman como miles solo si hay coma decimal o
    si el texto tiene la forma 1.234(.567)...; si no, el punto es decimal
    ("1250.5"). Los factores (miles=False) siguen aceptando "0.152" y "0,152".
    """

    widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})

    def __init__(self, *args, miles=False, **kwargs):
        self.miles = miles
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        if isinstance(value, str):
            value = value.strip()
            if self.miles and ("," in value or _PATRON_MILES.fullmatch(value)):
                value = value.replace(".", "")
            value = value.replace(",", ".")
        return super().to_python(value)

    def widget_attrs(self, widget):
        # Sin min/max/step de HTML: el campo de texto no debe rechazar la coma en el navegador.
        return {}

def catalogo_valores(campo, usuario, actual=None):
    """Valores ya conocidos de "mercado" o "instrumento" para el selector.

    Sale de las calificaciones existentes (y, para el mercado, de la corredora):
    no hay un catálogo oficial confirmado, así que no se inventa ninguno. Para
    un Corredor solo cuenta lo de su corredora que él puede ver (compartido y
    propio). El valor que ya tiene el registro se conserva aunque ya no esté
    en uso (valores históricos)."""
    registros = CalificacionTributaria.objects.all()
    corredoras = Corredora.objects.all()
    if usuario.rol == "CORREDOR":
        registros = registros.filter(corredora_id=usuario.corredora_id).filter(
            Q(propietario=usuario) | Q(propietario__isnull=True)
        )
        corredoras = corredoras.filter(pk=usuario.corredora_id)
    valores = set(registros.values_list(campo, flat=True))
    if campo == "mercado":
        valores |= set(corredoras.values_list("mercado", flat=True))
    if actual:
        valores.add(actual)
    return sorted(valor for valor in valores if valor)


class FormularioCalificacion(AvisoCamposObligatorios, forms.ModelForm):
    """Ingreso y edición manual de una calificación (RF-17, RF-18).

    El Corredor no ve el campo corredora: la vista la asigna desde su
    usuario en el servidor (RF-11). Decisión del líder (reemplaza D-07):
    solo el Administrador y el Analista escriben factores. Para el Corredor
    los campos factor_8 a factor_37 quedan deshabilitados (muestran los
    valores guardados) y el servidor ignora cualquier factor que envíe; sí
    puede editar los montos y los datos generales.
    """

    ejercicio = forms.IntegerField(
        label="Ejercicio", min_value=1000, max_value=9999,
        error_messages={"min_value": "El ejercicio debe tener 4 dígitos.",
                        "max_value": "El ejercicio debe tener 4 dígitos."},
    )
    estado = forms.ChoiceField(
        label="Estado", choices=[(clave, texto) for clave, (texto, _) in ESTADOS_CALIFICACION.items()],
    )
    rut_inversionista = forms.CharField(label="RUT del inversionista", max_length=12)

    class Meta:
        model = CalificacionTributaria
        fields = [
            "ejercicio", "mercado", "instrumento", "secuencia", "origen", "estado",
            "rut_inversionista", "corredora",
        ]
        labels = {
            "mercado": "Mercado", "instrumento": "Instrumento", "secuencia": "Secuencia",
            "origen": "Origen", "corredora": "Corredora",
        }

    def __init__(self, *args, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        if usuario.rol == "CORREDOR":
            del self.fields["corredora"]
            # Lo que crea o personaliza un Corredor es siempre una versión suya (origen CORREDOR).
            self.fields["origen"].choices = [("CORREDOR", "Corredor")]
        else:
            self.fields["corredora"].queryset = Corredora.objects.order_by("razon_social")

        # Mercado e instrumento: selector con los valores conocidos. El Corredor solo
        # elige entre ellos (se valida en el servidor); Administrador y Analista, que
        # dan de alta instrumentos nuevos, escriben el valor con sugerencias.
        for campo, etiqueta in (("mercado", "Mercado"),):
            actual = getattr(self.instance, campo) if self.instance.pk else (self.initial.get(campo))
            valores = catalogo_valores(campo, usuario, actual)
            if usuario.rol == "CORREDOR":
                self.fields[campo] = forms.ChoiceField(
                    label=etiqueta, choices=[("", "Selecciona…")] + [(valor, valor) for valor in valores],
                    error_messages={"invalid_choice": f"Selecciona un {etiqueta.lower()} de la lista."},
                )
            else:
                self.fields[campo].widget.attrs["list"] = f"catalogo-{campo}"
            setattr(self, f"catalogo_{campo}", valores)

        # Instrumento: desplegable con buscador (datalist) para todos los roles. Las
        # opciones salen del catálogo explícito de la demo según el mercado y el
        # navegador no ofrece sugerencias de su historial (autocomplete="off").
        self.fields["instrumento"].widget.attrs.update({
            "list": "catalogo-instrumento", "autocomplete": "off", "autocapitalize": "characters",
            "spellcheck": "false", "data-catalogo-instrumento": "",
        })

        # Un estado heredado (por ejemplo de una carga) se conserva como opción.
        estado_actual = self.instance.estado if self.instance.pk else None
        if estado_actual and estado_actual not in ESTADOS_CALIFICACION:
            self.fields["estado"].choices += [(estado_actual, estado_actual)]

        existentes = {}
        montos_existentes = {}
        if self.instance.pk:
            existentes = {f.numero_factor: f.valor for f in self.instance.factores.all()}
            montos_existentes = {m.numero_monto: m.valor for m in self.instance.montos.all()}
        # RF-21: los 29 montos, un campo por número (no se pueden repetir).
        for numero in NUMEROS_MONTO:
            self.fields[f"monto_{numero}"] = CampoDecimalConComa(
                miles=True,
                label=f"Monto {numero}", required=False, max_digits=18, decimal_places=2,
                initial=montos_existentes.get(numero),
            )
        # disabled: Django ignora lo enviado y usa el valor inicial (el guardado).
        self.factores_bloqueados = usuario.rol not in ROLES_FACTORES
        for numero in NUMEROS_FACTOR:
            self.fields[f"factor_{numero}"] = CampoDecimalConComa(
                label=f"Factor {numero}", required=False, max_digits=9, decimal_places=8,
                min_value=0, max_value=1, initial=existentes.get(numero), disabled=self.factores_bloqueados,
            )

    @property
    def catalogo_instrumento(self):
        """Opciones (código, nombre) del mercado que muestra el formulario ahora."""
        if self.is_bound:
            mercado = self.data.get(self.add_prefix("mercado"))
        else:
            mercado = self.initial.get("mercado") or (self.instance.mercado if self.instance.pk else None)
        return catalogo_de(mercado)

    @property
    def catalogo_instrumento_json(self):
        return catalogo_para_formulario()

    @property
    def campos_generales(self):
        return [campo for campo in self if not campo.name.startswith(("factor_", "monto_"))]

    @property
    def campos_montos(self):
        return [campo for campo in self if campo.name.startswith("monto_")]

    @property
    def campos_factores(self):
        return [campo for campo in self if campo.name.startswith("factor_")]

    def _errores_numeros_monto(self):
        """Montos enviados con número fuera de 1..29 o repetidos (RF-21)."""
        errores = []
        if not self.is_bound:
            return errores
        for clave in self.data:
            coincidencia = _PATRON_CAMPO_MONTO.fullmatch(clave)
            if not coincidencia:
                continue
            numero = int(coincidencia.group(1))
            if not MONTO_MIN <= numero <= MONTO_MAX:
                errores.append(f"El número de monto {numero} debe estar entre {MONTO_MIN} y {MONTO_MAX}.")
            elif hasattr(self.data, "getlist") and len(self.data.getlist(clave)) > 1:
                errores.append(f"El monto {numero} está repetido.")
        return errores

    def clean_rut_inversionista(self):
        return normalizar_rut(self.cleaned_data["rut_inversionista"])

    def clean(self):
        datos = super().clean()
        corredora = (
            self.usuario.corredora if self.usuario.rol == "CORREDOR" else datos.get("corredora")
        )
        clave = {
            campo: datos.get(campo)
            for campo in ("ejercicio", "mercado", "instrumento", "secuencia", "origen")
        }
        # La restricción única no se revisa sola cuando corredora no está en el
        # formulario (Corredor), por eso se valida aquí para todos los roles.
        for mensaje in self._errores_numeros_monto():
            self.add_error(None, mensaje)
        self._validar_instrumento(datos)
        if corredora is not None and all(valor not in (None, "") for valor in clave.values()):
            # La clave se revisa dentro del mismo ámbito: el de la versión privada
            # del Corredor o el de los registros compartidos.
            propietario = self.usuario if self.usuario.rol == "CORREDOR" else (
                self.instance.propietario if self.instance.pk else None
            )
            duplicadas = CalificacionTributaria.objects.filter(corredora=corredora, propietario=propietario, **clave)
            if self.instance.pk:
                duplicadas = duplicadas.exclude(pk=self.instance.pk)
            if duplicadas.exists():
                raise ValidationError(MENSAJE_DUPLICADA)
        return datos

    def _instrumento_conservado(self, codigo):
        """True si el código es el que ya tenía el registro (edición) o el heredado de
        la base (crear versión): un valor histórico fuera del catálogo se puede conservar."""
        if self.instance.pk:
            return codigo == self.instance.instrumento
        return codigo == self.initial.get("instrumento")

    def _validar_instrumento(self, datos):
        """Altas manuales: el código debe estar en el catálogo del mercado elegido.

        No cambia mayúsculas ni normaliza: se compara el valor tal como llega. Si el
        usuario cambia el instrumento, el nuevo código se valida; si lo conserva, no."""
        codigo, mercado = datos.get("instrumento"), datos.get("mercado")
        if not codigo or not mercado or self._instrumento_conservado(codigo):
            return
        mensaje = mensaje_instrumento_invalido(mercado, codigo)
        if mensaje:
            self.add_error("instrumento", mensaje)
            datos.pop("instrumento", None)

    def _get_validation_exclusions(self):
        # La clave de negocio ya se revisó en clean() con un mensaje claro;
        # excluir corredora evita que Django repita el error con su texto genérico.
        exclusiones = super()._get_validation_exclusions()
        exclusiones.add("corredora")
        return exclusiones

    def factores(self):
        """Todos los factores 8 a 37; un campo vacío queda en None y se elimina al guardar.

        Para el Corredor devuelve {}: sus factores no se modifican nunca."""
        if self.factores_bloqueados:
            return {}
        return {numero: self.cleaned_data.get(f"factor_{numero}") for numero in NUMEROS_FACTOR}

    def montos(self):
        """Todos los montos 1 a 29; un campo vacío queda en None y se elimina al guardar."""
        return {numero: self.cleaned_data.get(f"monto_{numero}") for numero in NUMEROS_MONTO}

    def calcular(self):
        """Botón "Calcular" (RF-22, RF-25): obtiene los factores desde los montos.

        No guarda nada. Devuelve (formulario, errores, advertencia):
        - formulario: uno nuevo, sin ligar, con lo que el usuario escribió y
          los factores 8 a 36 reemplazados por los calculados (vacío si su
          monto no se ingresó; el factor 37 se conserva). El usuario puede
          revisarlos y editarlos antes de grabar; al guardar se validan otra vez.
        - errores: mensajes que impidieron calcular (montos inválidos o suma
          cero); en ese caso los factores no cambian.
        - advertencia: si los factores calculados no cumplen las reglas.
        """
        errores = self._errores_numeros_monto()
        montos = {}
        for numero in NUMEROS_MONTO:
            nombre = f"monto_{numero}"
            try:
                montos[numero] = self.fields[nombre].clean(self[nombre].data)
            except ValidationError as error:
                errores.extend(f"Monto {numero}: {mensaje}" for mensaje in error.messages)

        iniciales = {nombre: self[nombre].data for nombre in self.fields}
        advertencia = None
        if not errores:
            try:
                calculados = calcular_factores(montos)
            except ValidationError as error:
                errores.extend(error.messages)
            else:
                for numero in NUMEROS_MONTO:
                    numero_factor = numero + DESPLAZAMIENTO_FACTOR
                    valor = calculados.get(numero_factor)
                    iniciales[f"factor_{numero_factor}"] = "" if valor is None else format(valor, "f")
                advertencia = _advertencia_factores(iniciales)

        # type(self): FormularioVersion conserva su origen fijo al recalcular.
        formulario = type(self)(initial=iniciales, instance=self.instance, usuario=self.usuario)
        return formulario, errores, advertencia


ORIGEN_VERSION = "CORREDOR"


class FormularioVersion(FormularioCalificacion):
    """P2 (image20): "Crear versión" de un registro de la Bolsa.

    Es el formulario de alta con el origen fijo en CORREDOR: la versión no
    puede volver a ser BOLSA. Los datos de la Bolsa llegan como initial
    (datos_version) y la clave de negocio se revisa igual que en el alta.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["origen"].choices = [
            (clave, texto) for clave, texto in CalificacionTributaria.ORIGENES if clave == ORIGEN_VERSION
        ]
        # RF-12 / informe 5.2: la versión es de la misma corredora que el
        # registro de la Bolsa; Admin y Analista no pueden asignarla a otra.
        if "corredora" in self.fields:
            self.fields["corredora"].disabled = True


def datos_version(bolsa):
    """initial del formulario de versión: datos generales, montos y factores
    del registro de la Bolsa, con origen CORREDOR."""
    iniciales = {
        campo: getattr(bolsa, campo)
        for campo in ("ejercicio", "mercado", "instrumento", "secuencia", "estado", "rut_inversionista")
    }
    iniciales.update({"origen": ORIGEN_VERSION, "corredora": bolsa.corredora_id})
    iniciales.update({f"monto_{m.numero_monto}": m.valor for m in bolsa.montos.all()})
    iniciales.update({f"factor_{f.numero_factor}": f.valor for f in bolsa.factores.all()})
    return iniciales


def _advertencia_factores(iniciales):
    """Revisa las reglas de factores sobre los valores que quedarán en pantalla."""
    factores = {}
    for numero in NUMEROS_FACTOR:
        texto = str(iniciales.get(f"factor_{numero}") or "").strip().replace(",", ".")
        if not texto:
            continue
        try:
            factores[numero] = Decimal(texto)
        except InvalidOperation:
            continue  # Un valor inválido escrito por el usuario se informa al guardar.
    try:
        validar_factores(factores)
    except ValidationError as error:
        return (
            "Los factores calculados no cumplen las reglas: " + " ".join(error.messages)
            + " Ajústalos antes de guardar."
        )
    return None

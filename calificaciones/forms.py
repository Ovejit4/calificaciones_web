"""Formularios del mantenedor de calificaciones (RF-15, RF-16, RF-17, RF-18)."""
from django import forms
from django.core.exceptions import ValidationError

from .models import CalificacionTributaria, Corredora
from .validadores import FACTOR_MAX, FACTOR_MIN, normalizar_rut

ESTADOS_CALIFICACION = {
    "PENDIENTE": ("Pendiente", ""),
    "EN_REVISION": ("En revisión", "review"),
    "DECLARADO": ("Declarado", "success"),
}

NUMEROS_FACTOR = range(FACTOR_MIN, FACTOR_MAX + 1)
MENSAJE_DUPLICADA = (
    "Ya existe una calificación con la misma corredora, ejercicio, mercado, "
    "instrumento, secuencia y origen."
)


def texto_estado(estado):
    return ESTADOS_CALIFICACION.get(estado, (estado, ""))[0]


def clase_estado(estado):
    return ESTADOS_CALIFICACION.get(estado, ("", ""))[1]


class FiltrosCalificaciones(forms.Form):
    """Filtros combinables. Las opciones salen de los registros que el
    usuario puede ver, nunca de toda la tabla."""

    ejercicio = forms.ChoiceField(label="Ejercicio", required=False)
    mercado = forms.ChoiceField(label="Mercado", required=False)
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
            "ejercicio": "ejercicio", "mercado": "mercado", "origen": "origen",
            "corredora": "corredora_id", "estado": "estado",
        }
        filtros = {campos[campo]: valor for campo, valor in self.cleaned_data.items() if valor}
        return registros.filter(**filtros)



class CampoDecimalConComa(forms.DecimalField):
    """DecimalField que acepta coma o punto como separador decimal ("0,15" o "0.15")."""

    widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})

    def to_python(self, value):
        if isinstance(value, str):
            value = value.strip().replace(",", ".")
        return super().to_python(value)

    def widget_attrs(self, widget):
        # Sin min/max/step de HTML: el campo de texto no debe rechazar la coma en el navegador.
        return {}

class FormularioCalificacion(forms.ModelForm):
    """Ingreso y edición manual de una calificación (RF-17, RF-18).

    El Corredor no ve el campo corredora: la vista la asigna desde su
    usuario en el servidor (RF-11). Decisión D-07: el Corredor ingresa
    los factores directamente.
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
        else:
            self.fields["corredora"].queryset = Corredora.objects.order_by("razon_social")

        # Un estado heredado (por ejemplo de una carga) se conserva como opción.
        estado_actual = self.instance.estado if self.instance.pk else None
        if estado_actual and estado_actual not in ESTADOS_CALIFICACION:
            self.fields["estado"].choices += [(estado_actual, estado_actual)]

        existentes = {}
        if self.instance.pk:
            existentes = {f.numero_factor: f.valor for f in self.instance.factores.all()}
        for numero in NUMEROS_FACTOR:
            self.fields[f"factor_{numero}"] = CampoDecimalConComa(
                label=f"Factor {numero}", required=False, max_digits=9, decimal_places=8,
                min_value=0, max_value=1, initial=existentes.get(numero),
            )

    @property
    def campos_generales(self):
        return [campo for campo in self if not campo.name.startswith("factor_")]

    @property
    def campos_factores(self):
        return [campo for campo in self if campo.name.startswith("factor_")]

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
        if corredora is not None and all(valor not in (None, "") for valor in clave.values()):
            duplicadas = CalificacionTributaria.objects.filter(corredora=corredora, **clave)
            if self.instance.pk:
                duplicadas = duplicadas.exclude(pk=self.instance.pk)
            if duplicadas.exists():
                raise ValidationError(MENSAJE_DUPLICADA)
        return datos

    def _get_validation_exclusions(self):
        # La clave de negocio ya se revisó en clean() con un mensaje claro;
        # excluir corredora evita que Django repita el error con su texto genérico.
        exclusiones = super()._get_validation_exclusions()
        exclusiones.add("corredora")
        return exclusiones

    def factores(self):
        """Todos los factores 8 a 37; un campo vacío queda en None y se elimina al guardar."""
        return {numero: self.cleaned_data.get(f"factor_{numero}") for numero in NUMEROS_FACTOR}

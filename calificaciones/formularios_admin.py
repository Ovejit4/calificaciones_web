"""Formularios de administración de usuarios y corredoras (RF-51 a RF-53)."""
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q, Value
from django.db.models.functions import Replace
from django.utils import timezone

from .forms import AvisoCamposObligatorios
from .models import Corredora, Usuario
from .validadores import normalizar_rut

MENSAJE_RUT_USUARIO_DUPLICADO = "Ya existe un usuario con este RUT."
MENSAJE_CORREO_DUPLICADO = "Ya existe un usuario con este correo."
MENSAJE_RUT_CORREDORA_DUPLICADO = "Ya existe una corredora con este RUT."
MENSAJE_QUITARSE_ADMIN = "No puede quitarse a sí mismo el rol de Administrador."


def rut_compacto(valor):
    """'12.345.678-5' -> '123456785' (para buscar con o sin puntos ni guion)."""
    return "".join(letra for letra in valor.upper() if letra.isalnum())


def filtrar_nombre_o_rut(registros, consulta, campo_nombre):
    """Busca por nombre (contiene, sin distinguir mayúsculas) o por RUT
    escrito con o sin puntos y guion."""
    consulta = consulta.strip()
    if not consulta:
        return registros
    condicion = Q(**{f"{campo_nombre}__icontains": consulta})
    compacto = rut_compacto(consulta)
    if compacto:
        registros = registros.annotate(
            rut_sin_formato=Replace(Replace("rut", Value("."), Value("")), Value("-"), Value("")),
        )
        condicion |= Q(rut_sin_formato__icontains=compacto)
    return registros.filter(condicion)


def _limpiar_rut(valor):
    try:
        return normalizar_rut(valor)
    except ValidationError:
        raise ValidationError("RUT inválido.")


class FiltrosUsuarios(forms.Form):
    buscar = forms.CharField(label="Nombre o RUT", required=False, max_length=80)
    rol = forms.ChoiceField(label="Rol", required=False, choices=[("", "Todos"), *Usuario.ROLES])
    estado = forms.ChoiceField(label="Estado", required=False, choices=[("", "Todos"), *Usuario.ESTADOS])

    def filtrar(self, registros):
        datos = self.cleaned_data
        registros = filtrar_nombre_o_rut(registros, datos["buscar"], "nombre")
        if datos["rol"]:
            registros = registros.filter(rol=datos["rol"])
        estado = datos["estado"]
        if estado:
            ahora = timezone.now()
            bloqueado = Q(bloqueado=True) | Q(bloqueado_hasta__gt=ahora)
            if estado == Usuario.ESTADO_INACTIVO:
                registros = registros.filter(is_active=False)
            elif estado == Usuario.ESTADO_BLOQUEADO:
                registros = registros.filter(bloqueado, is_active=True)
            else:
                registros = registros.filter(is_active=True).exclude(bloqueado)
        return registros


class FiltrosCorredoras(forms.Form):
    buscar = forms.CharField(label="Razón social o RUT", required=False, max_length=80)
    mercado = forms.ChoiceField(label="Mercado", required=False)

    def __init__(self, datos):
        super().__init__(datos)
        mercados = sorted(set(Corredora.objects.values_list("mercado", flat=True)))
        self.fields["mercado"].choices = [("", "Todos")] + [(valor, valor) for valor in mercados]

    def filtrar(self, registros):
        registros = filtrar_nombre_o_rut(registros, self.cleaned_data["buscar"], "razon_social")
        if self.cleaned_data["mercado"]:
            registros = registros.filter(mercado=self.cleaned_data["mercado"])
        return registros


class FormularioUsuario(AvisoCamposObligatorios, forms.ModelForm):
    """Alta de usuario. El auth_user_id lo entrega Supabase Auth al guardar."""

    corredora = forms.ModelChoiceField(
        label="Corredora", queryset=Corredora.objects.order_by("razon_social"), empty_label="Selecciona",
    )

    class Meta:
        model = Usuario
        fields = ["nombre", "rut", "email", "rol", "corredora"]
        labels = {"nombre": "Nombre", "rut": "RUT", "email": "Correo", "rol": "Rol"}

    def clean_nombre(self):
        return self.cleaned_data["nombre"].strip()

    def clean_rut(self):
        rut = _limpiar_rut(self.cleaned_data["rut"])
        if Usuario.objects.filter(rut=rut).exists():
            raise ValidationError(MENSAJE_RUT_USUARIO_DUPLICADO)
        return rut

    def clean_email(self):
        correo = self.cleaned_data["email"].strip().lower()
        if Usuario.objects.filter(email__iexact=correo).exists():
            raise ValidationError(MENSAJE_CORREO_DUPLICADO)
        return correo


class FormularioCambioUsuario(AvisoCamposObligatorios, forms.Form):
    """Cambio de rol y corredora (RF-51)."""

    rol = forms.ChoiceField(label="Rol", choices=Usuario.ROLES)
    corredora = forms.ModelChoiceField(
        label="Corredora", queryset=Corredora.objects.order_by("razon_social"), empty_label=None,
    )

    def __init__(self, datos, *, usuario, editor):
        super().__init__(datos, initial={"rol": usuario.rol, "corredora": usuario.corredora_id})
        self.usuario = usuario
        self.editor = editor

    def clean_rol(self):
        rol = self.cleaned_data["rol"]
        if self.usuario.pk == self.editor.pk and rol != "ADMIN":
            raise ValidationError(MENSAJE_QUITARSE_ADMIN)
        return rol


class FormularioCorredora(AvisoCamposObligatorios, forms.ModelForm):
    class Meta:
        model = Corredora
        fields = ["rut", "razon_social", "mercado"]
        labels = {"rut": "RUT", "razon_social": "Razón social", "mercado": "Mercado"}

    def clean_rut(self):
        rut = _limpiar_rut(self.cleaned_data["rut"])
        duplicada = Corredora.objects.filter(rut=rut)
        if self.instance.pk:
            duplicada = duplicada.exclude(pk=self.instance.pk)
        if duplicada.exists():
            raise ValidationError(MENSAJE_RUT_CORREDORA_DUPLICADO)
        return rut

    def clean_razon_social(self):
        return self.cleaned_data["razon_social"].strip()

    def clean_mercado(self):
        return self.cleaned_data["mercado"].strip()

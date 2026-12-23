from django import forms

from actuators.models import Actuator, TasmotaAction
from ingestion.models import Camera
from plates.models import ListVehicles, Vehicle, normalize_plate
from rules.models import ActivationRule

from .models import SystemParameters


class SystemParametersForm(forms.ModelForm):
    class Meta:
        model = SystemParameters
        fields = ["face_match_min_similarity", "recent_events_page_size"]
        labels = {
            "face_match_min_similarity": "Similitud facial mínima",
            "recent_events_page_size": "Detecciones por página",
        }
        help_texts = {
            "face_match_min_similarity": (
                "Valor entre 0 y 1. Un valor mayor exige más similitud; "
                "solo se aplica a nuevas detecciones."
            ),
            "recent_events_page_size": "Cantidad de filas por página, entre 1 y 100.",
        }
        widgets = {
            "face_match_min_similarity": forms.NumberInput(
                attrs={"min": "0", "max": "1", "step": "0.0001"}
            ),
            "recent_events_page_size": forms.NumberInput(
                attrs={"min": "1", "max": "100", "step": "1"}
            ),
        }


class RecentEventsFilterForm(forms.Form):
    date = forms.DateField(
        required=False,
        label="Fecha",
        widget=forms.DateInput(attrs={"type": "date"}),
        error_messages={"invalid": "Ingresa una fecha válida."},
    )
    camera = forms.CharField(
        required=False, max_length=128, label="Cámara",
        widget=forms.TextInput(attrs={"list": "recent-event-cameras"}),
    )
    type = forms.ChoiceField(
        required=False,
        label="Tipo",
        choices=(("", "Todos"), ("plate", "Patente"), ("person", "Persona")),
        error_messages={"invalid_choice": "Selecciona un tipo válido."},
    )


class CameraForm(forms.ModelForm):
    class Meta:
        model = Camera
        fields = ["name"]
        labels = {"name": "Nombre de la cámara"}
        help_texts = {"name": "Debe coincidir con el identificador que envía la cámara."}

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        duplicates = Camera.objects.filter(name=name)
        if self.instance.pk:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise forms.ValidationError("Ya existe una cámara con ese nombre.")
        return name


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ["plate", "make", "model", "color", "active"]
        labels = {
            "plate": "Patente",
            "make": "Marca",
            "model": "Modelo",
            "color": "Color",
            "active": "Vehículo activo en whitelist",
        }
        help_texts = {
            "plate": "Se guardará en mayúsculas y sin espacios ni separadores.",
            "make": "Opcional.",
            "model": "Opcional.",
            "color": "Opcional.",
        }

    def clean_plate(self):
        plate = normalize_plate(self.cleaned_data["plate"])
        if not plate:
            raise forms.ValidationError("Ingresa una patente válida.")
        if len(plate) > 15:
            raise forms.ValidationError("La patente no puede superar 15 caracteres.")
        duplicates = Vehicle.objects.filter(plate=plate)
        if self.instance.pk:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise forms.ValidationError("Ya existe un vehículo con esa patente.")
        return plate


class ListVehiclesForm(forms.ModelForm):
    class Meta:
        model = ListVehicles
        fields = ["name", "vehicles"]
        labels = {
            "name": "Nombre de la lista",
            "vehicles": "Vehículos",
        }
        help_texts = {
            "vehicles": "Selecciona uno o más vehículos para esta lista.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehicles"].widget = forms.SelectMultiple(attrs={"hidden": True})
        self.fields["vehicles"].queryset = Vehicle.objects.order_by("plate")


class ActivationRuleForm(forms.ModelForm):
    class Meta:
        model = ActivationRule
        fields = [
            "vehicle_list",
            "actuator",
            "action",
            "camera",
            "min_confidence",
            "run_immediately",
            "active",
        ]
        labels = {
            "vehicle_list": "Lista de vehículos",
            "actuator": "Actuador",
            "action": "Acción",
            "camera": "Cámara",
            "min_confidence": "Confianza mínima",
            "run_immediately": "Ejecutar automáticamente",
            "active": "Regla activa",
        }
        help_texts = {
            "vehicle_list": "La regla se evalúa cuando la patente está en esta lista.",
            "camera": (
                "Opcional. Si se elige, la regla solo aplica a eventos de esta "
                "cámara; si no, aplica a todas."
            ),
            "min_confidence": "Valor entre 0 y 1.",
            "run_immediately": (
                "Si está activado, el worker envía la acción automáticamente "
                "al coincidir la regla."
            ),
        }
        widgets = {
            "min_confidence": forms.NumberInput(
                attrs={"min": "0", "max": "1", "step": "0.0001"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehicle_list"].queryset = ListVehicles.objects.order_by("name")
        self.fields["actuator"].queryset = Actuator.objects.order_by("name")
        self.fields["camera"].queryset = Camera.objects.order_by("name")
        self.fields["camera"].empty_label = "Todas las cámaras"
        self.fields["action"].queryset = TasmotaAction.objects.filter(
            actuator__isnull=False
        ).select_related("actuator").order_by("name")

        actuator_id = (
            self.data.get("actuator")
            or self.initial.get("actuator")
            or getattr(self.instance, "actuator_id", None)
        )
        if actuator_id:
            self.fields["action"].queryset = self.fields["action"].queryset.filter(
                actuator_id=actuator_id
            )

    def clean(self):
        cleaned_data = super().clean()
        vehicle_list = cleaned_data.get("vehicle_list")
        actuator = cleaned_data.get("actuator")
        action = cleaned_data.get("action")

        if vehicle_list is not None and not vehicle_list.vehicles.exists():
            self.add_error(
                "vehicle_list",
                "Agrega al menos un vehículo a esta lista antes de usarla.",
            )
        if (
            actuator is not None
            and action is not None
            and action.actuator_id != actuator.id
        ):
            self.add_error("action", "La acción debe pertenecer al actuador elegido.")
        return cleaned_data

from django import forms

from actuators.models import Actuator, TasmotaAction
from plates.models import ListVehicles, Vehicle, normalize_plate
from rules.models import ActivationRule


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
        self.fields["vehicles"].queryset = Vehicle.objects.order_by("plate")
        self.fields["vehicles"].widget = forms.CheckboxSelectMultiple()


class ActivationRuleForm(forms.ModelForm):
    class Meta:
        model = ActivationRule
        fields = [
            "vehicle_list",
            "actuator",
            "action",
            "min_confidence",
            "run_immediately",
            "active",
        ]
        labels = {
            "vehicle_list": "Lista de vehículos",
            "actuator": "Actuador",
            "action": "Acción",
            "min_confidence": "Confianza mínima",
            "run_immediately": "Ejecutar automáticamente",
            "active": "Regla activa",
        }
        help_texts = {
            "vehicle_list": "La regla se evalúa cuando la patente está en esta lista.",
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

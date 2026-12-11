from django import forms

from .models import Actuator, TasmotaAction


class ActuatorForm(forms.ModelForm):
    password = forms.CharField(
        label="Nueva contraseña",
        max_length=256,
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = Actuator
        fields = ["name", "ip", "user", "password", "active"]
        labels = {
            "name": "Nombre",
            "ip": "Dirección IP",
            "user": "Usuario",
            "active": "Actuador activo",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["clear_password"] = forms.BooleanField(
            label="Quitar contraseña guardada",
            required=False,
        )
        self.order_fields(
            ["name", "ip", "user", "password", "clear_password", "active"]
        )

        if self.instance.pk and self.instance.password:
            self.fields["password"].help_text = (
                "Contraseña actual: ********. Déjalo vacío para conservarla."
            )
        else:
            self.fields["password"].help_text = (
                "Opcional. Ingresa una contraseña nueva si el actuador la requiere."
            )

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        clear_password = cleaned_data.get("clear_password")

        if clear_password and password:
            self.add_error(
                "clear_password",
                "Ingresa una contraseña nueva o marca quitar la contraseña, no ambas.",
            )
        elif clear_password:
            cleaned_data["password"] = ""
        elif self.instance.pk and not password:
            cleaned_data["password"] = self.instance.password or ""

        return cleaned_data


class TasmotaActionForm(forms.ModelForm):
    class Meta:
        model = TasmotaAction
        fields = ["actuator", "name", "command"]
        labels = {
            "actuator": "Actuador (opcional)",
            "name": "Nombre",
            "command": "Comando Tasmota",
        }
        help_texts = {
            "command": "Comando que se enviará al actuador al ejecutar esta acción.",
        }

    def clean_command(self):
        command = self.cleaned_data["command"]
        if not command.strip():
            raise forms.ValidationError("Ingresa un comando Tasmota.")
        if "\r" in command or "\n" in command:
            raise forms.ValidationError("El comando no puede contener saltos de línea.")
        return command

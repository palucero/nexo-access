import ipaddress

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.db import models
from fernet_fields import EncryptedCharField


def validate_local_ip(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise ValidationError("ip must be a valid IP address") from exc
    if not address.is_private:
        raise ValidationError("ip must be an isolated local network address")


class Actuator(models.Model):
    name = models.CharField(max_length=128)
    ip = models.GenericIPAddressField(validators=[validate_local_ip])
    user = models.CharField(max_length=128, blank=True)
    password = EncryptedCharField(max_length=256, blank=True, null=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class TasmotaAction(models.Model):
    actuator = models.ForeignKey(
        Actuator,
        related_name="actions",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=128)
    command = models.CharField(
        max_length=1024,
        help_text="Raw Tasmota command text, encoded once when a URL is built",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actuator", "name"],
                condition=Q(actuator__isnull=False),
                name="unique_action_name_per_actuator",
            )
        ]

    def __str__(self):
        return self.name

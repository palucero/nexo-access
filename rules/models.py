from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from actuators.models import Actuator, TasmotaAction
from plates.models import ListVehicles


class ActivationRule(models.Model):
    vehicle_list = models.ForeignKey(
        ListVehicles,
        related_name="activation_rules",
        on_delete=models.PROTECT,
    )
    actuator = models.ForeignKey(
        Actuator,
        related_name="activation_rules",
        on_delete=models.PROTECT,
    )
    action = models.ForeignKey(
        TasmotaAction,
        related_name="activation_rules",
        on_delete=models.PROTECT,
    )
    camera = models.ForeignKey(
        "ingestion.Camera",
        related_name="activation_rules",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    run_immediately = models.BooleanField(default=True)
    min_confidence = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default="0",
        validators=[MinValueValidator(0), MaxValueValidator(1)],
    )
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

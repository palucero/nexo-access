import re

from django.db import models


def normalize_plate(value):
    return "".join(re.findall(r"[A-Z0-9]", value.upper()))


class Vehicle(models.Model):
    plate = models.CharField(
        max_length=15,
        unique=True,
        help_text="Whitelist normalized to uppercase letters and digits",
    )
    make = models.CharField(max_length=128, blank=True, default="")
    model = models.CharField(max_length=128, blank=True, default="")
    color = models.CharField(max_length=128, blank=True, default="")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.plate = normalize_plate(self.plate)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.plate


class ListVehicles(models.Model):
    name = models.CharField(max_length=128, unique=True)
    vehicles = models.ManyToManyField(
        Vehicle,
        related_name="vehicle_lists",
        blank=True,
    )

    def __str__(self):
        return self.name

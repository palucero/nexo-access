import uuid

from django.db import models


class Camera(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class DetectionEvent(models.Model):
    class Type(models.TextChoices):
        VEHICLE = "vehicle", "Vehicle"
        PERSON = "person", "Person"

    type = models.CharField(max_length=7, choices=Type.choices, default=Type.VEHICLE)
    schema_version = models.PositiveSmallIntegerField()
    camera_id = models.CharField(max_length=128)
    read_id = models.CharField(max_length=128, unique=True)
    timestamp = models.DateTimeField()
    data = models.JSONField(null=True, blank=True)
    valid = models.BooleanField()
    confidence = models.DecimalField(max_digits=5, decimal_places=4)
    plate_image_uri = models.CharField(max_length=1024, blank=True)
    vehicle_image_uri = models.CharField(max_length=1024, blank=True)
    image = models.BinaryField(null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]


class RejectedDetection(models.Model):
    read_id = models.CharField(max_length=128, blank=True)
    camera_id = models.CharField(max_length=128, blank=True)
    reason_code = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

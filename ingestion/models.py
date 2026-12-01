from django.db import models


class DetectionEvent(models.Model):
    schema_version = models.PositiveSmallIntegerField()
    camera_id = models.CharField(max_length=128)
    read_id = models.CharField(max_length=128, unique=True)
    timestamp = models.DateTimeField()
    plate = models.CharField(max_length=15)
    valid = models.BooleanField()
    confidence = models.DecimalField(max_digits=5, decimal_places=4)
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

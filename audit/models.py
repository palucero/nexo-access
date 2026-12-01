from django.db import models


class OutboxItem(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    detection = models.ForeignKey(
        "ingestion.DetectionEvent",
        related_name="outbox",
        on_delete=models.PROTECT,
    )
    rule = models.ForeignKey(
        "rules.ActivationRule",
        related_name="outbox_items",
        on_delete=models.PROTECT,
    )
    actuator = models.ForeignKey(
        "actuators.Actuator",
        related_name="outbox_items",
        on_delete=models.PROTECT,
    )
    action = models.ForeignKey(
        "actuators.TasmotaAction",
        related_name="outbox_items",
        on_delete=models.PROTECT,
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    result_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("detection", "rule")


class ActivationAudit(models.Model):
    read_id = models.CharField(max_length=128)
    rule_id = models.PositiveBigIntegerField(null=True, blank=True)
    decision = models.CharField(max_length=64)
    action_name = models.CharField(max_length=128, blank=True)
    result = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

from django.db import models

from audit.models import ActivationAudit, OutboxItem
from plates.models import Plate


def evaluate_detection(event):
    if not event.valid:
        ActivationAudit.objects.create(
            read_id=event.read_id,
            decision="rejected_invalid",
            result="no_action",
        )
        return

    matching_plate = Plate.objects.filter(
        plate=event.plate,
        active=True,
    ).first()
    if matching_plate is None:
        ActivationAudit.objects.create(
            read_id=event.read_id,
            decision="plate_not_allowed",
            result="no_action",
        )
        return

    rules = matching_plate.activation_rules.filter(
        active=True,
        actuator__active=True,
        action__actuator_id=models.F("actuator_id"),
    ).select_related("actuator", "action")

    scheduled = False
    for rule in rules:
        if event.confidence < rule.min_confidence:
            ActivationAudit.objects.create(
                read_id=event.read_id,
                rule_id=rule.id,
                decision="confidence_below_threshold",
                action_name=rule.action.name,
                result="no_action",
            )
            continue

        OutboxItem.objects.get_or_create(
            detection=event,
            rule=rule,
            defaults={
                "actuator": rule.actuator,
                "action": rule.action,
            },
        )
        ActivationAudit.objects.create(
            read_id=event.read_id,
            rule_id=rule.id,
            decision="action_scheduled",
            action_name=rule.action.name,
            result="pending",
        )
        scheduled = True

    if not scheduled:
        matching_rule_count = rules.count()
        if matching_rule_count == 0:
            ActivationAudit.objects.create(
                read_id=event.read_id,
                decision="no_matching_rule",
                result="no_action",
            )

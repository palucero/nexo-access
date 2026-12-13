from django.db.models import F, Q

from audit.models import ActivationAudit, OutboxItem
from rules.models import ActivationRule
from plates.models import Vehicle


def evaluate_detection(event):
    if not event.valid:
        ActivationAudit.objects.create(
            read_id=event.read_id,
            decision="rejected_invalid",
            result="no_action",
        )
        return

    matching_vehicle = Vehicle.objects.filter(
        plate=event.plate,
        active=True,
    ).first()
    if matching_vehicle is None:
        ActivationAudit.objects.create(
            read_id=event.read_id,
            decision="vehicle_not_allowed",
            result="no_action",
        )
        return

    rules = (
        ActivationRule.objects.filter(
            vehicle_list__vehicles=matching_vehicle,
            active=True,
            actuator__active=True,
            action__actuator_id=F("actuator_id"),
        )
        .filter(Q(camera__isnull=True) | Q(camera__name=event.camera_id))
        .select_related("actuator", "action")
        .distinct()
    )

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

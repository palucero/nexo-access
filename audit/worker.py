import urllib.error
import urllib.request
from django.db import transaction
from django.utils import timezone

from .models import ActivationAudit, OutboxItem
from actuators.tasmota import build_tasmota_url


def process_pending_items(limit=100):
    processed = 0
    with transaction.atomic():
        items = list(
            OutboxItem.objects.select_for_update(skip_locked=True)
            .filter(status=OutboxItem.Status.PENDING)
            .select_related("detection", "actuator", "action")[:limit]
        )
        for item in items:
            item.status = OutboxItem.Status.PROCESSING
            item.save(update_fields=["status"])

    for item in items:
        process_item(item)
        processed += 1
    return processed


def process_item(item):
    read_id = item.detection.read_id
    try:
        url = build_tasmota_url(item.actuator, item.action.command)
        request = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(request, timeout=3) as response:
            status_code = response.status
            if status_code >= 400:
                raise urllib.error.HTTPError(
                    url,
                    status_code,
                    "Tasmota rejected the request",
                    response.headers,
                    None,
                )
        item.status = OutboxItem.Status.SENT
        item.result_code = f"http_{status_code}"
        result = "sent"
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as exc:
        item.status = OutboxItem.Status.FAILED
        if isinstance(exc, urllib.error.HTTPError):
            item.result_code = f"http_{exc.code}"
        elif isinstance(exc, TimeoutError):
            item.result_code = "timeout"
        elif isinstance(exc, ValueError):
            item.result_code = "invalid_configuration"
        else:
            item.result_code = "network_error"
        result = "failed"

    item.processed_at = timezone.now()
    item.save(update_fields=["status", "result_code", "processed_at"])
    ActivationAudit.objects.create(
        read_id=read_id,
        rule_id=item.rule_id,
        decision="action_sent" if result == "sent" else "action_failed",
        action_name=item.action.name,
        result=result,
    )

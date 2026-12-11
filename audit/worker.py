import logging
import urllib.error
import urllib.request
from django.db import transaction
from django.utils import timezone

from .models import ActivationAudit, OutboxItem
from actuators.tasmota import build_tasmota_url, describe_tasmota_url


logger = logging.getLogger(__name__)


def process_pending_items(limit=100, immediate_only=False):
    pending = OutboxItem.objects.filter(status=OutboxItem.Status.PENDING)
    if immediate_only:
        pending = pending.filter(rule__run_immediately=True)

    processed = 0
    with transaction.atomic():
        items = list(
            pending.select_for_update(skip_locked=True)
            .select_related("detection", "rule", "actuator", "action")[:limit]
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
        url_template = describe_tasmota_url(item.actuator)
        logger.debug(
            "Dispatching detection: read_id=%s rule_id=%s runImmediately=%s "
            "actuator_id=%s action_id=%s action_name=%s url_template=%s",
            _safe_log_label(read_id),
            item.rule_id,
            item.rule.run_immediately,
            item.actuator_id,
            item.action_id,
            _safe_log_label(item.action.name),
            url_template,
        )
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
            logger.debug(
                "Actuator GET response: read_id=%s actuator_id=%s action_id=%s "
                "http_status=%s response_bytes=%s",
                _safe_log_label(read_id),
                item.actuator_id,
                item.action_id,
                status_code,
                _response_size(response.headers),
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
        logger.warning(
            "Actuator GET failed: read_id=%s actuator_id=%s action_id=%s result=%s",
            _safe_log_label(read_id),
            item.actuator_id,
            item.action_id,
            item.result_code,
        )

    item.processed_at = timezone.now()
    item.save(update_fields=["status", "result_code", "processed_at"])
    ActivationAudit.objects.create(
        read_id=read_id,
        rule_id=item.rule_id,
        decision="action_sent" if result == "sent" else "action_failed",
        action_name=item.action.name,
        result=result,
    )


def _safe_log_label(value):
    return "".join(character for character in value if character.isprintable())[:128]


def _response_size(headers):
    content_length = headers.get("Content-Length") if headers is not None else None
    if isinstance(content_length, str) and content_length.isdecimal():
        return int(content_length)
    return "unknown"

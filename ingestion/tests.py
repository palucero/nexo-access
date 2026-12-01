from django.test import override_settings
from rest_framework.test import APITestCase

from actuators.models import Actuator, TasmotaAction
from audit.models import ActivationAudit, OutboxItem
from .models import DetectionEvent, RejectedDetection
from plates.models import Plate
from rules.models import ActivationRule


@override_settings(NEXO_INTEGRATION_BEARER_TOKEN="test-integration-token")
class DetectionEventViewTests(APITestCase):
    url = "/api/detections/"

    def valid_payload(self, read_id="read-001"):
        return {
            "schema_version": 1,
            "camera_id": "camera-01",
            "read_id": read_id,
            "timestamp": "2026-12-01T19:42:39.435-03:00",
            "plate": " ab-123 cd ",
            "valid": True,
            "confidence": "0.9876",
        }

    def auth_headers(self):
        return {"HTTP_AUTHORIZATION": "Bearer test-integration-token"}

    def test_accepts_valid_event_and_normalizes_plate(self):
        response = self.client.post(
            self.url,
            self.valid_payload(),
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 202)
        event = DetectionEvent.objects.get(read_id="read-001")
        self.assertEqual(event.plate, "AB123CD")

    def test_duplicate_read_id_is_idempotent(self):
        payload = self.valid_payload()

        first = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )
        second = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(DetectionEvent.objects.filter(read_id="read-001").count(), 1)

    def test_rejects_missing_or_invalid_bearer(self):
        response = self.client.post(
            self.url,
            self.valid_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(DetectionEvent.objects.exists())

    def test_rejects_unsupported_schema_without_persisting_plate(self):
        payload = self.valid_payload(read_id="read-schema")
        payload["schema_version"] = 2

        response = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["reason_code"], "unsupported_schema")
        rejected = RejectedDetection.objects.get(read_id="read-schema")
        self.assertEqual(rejected.reason_code, "unsupported_schema")
        self.assertFalse(DetectionEvent.objects.exists())

    def test_rejects_timestamp_outside_required_format(self):
        payload = self.valid_payload(read_id="read-time")
        payload["timestamp"] = "2026-12-01T19:42:39Z"

        response = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["reason_code"], "invalid_timestamp")
        self.assertFalse(DetectionEvent.objects.exists())

    def test_rejects_confidence_outside_zero_to_one(self):
        payload = self.valid_payload(read_id="read-confidence")
        payload["confidence"] = "1.0001"

        response = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(DetectionEvent.objects.exists())

    def test_matching_rule_schedules_exactly_one_outbox_item(self):
        plate = Plate.objects.create(plate="AB123CD")
        actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        action = TasmotaAction.objects.create(
            actuator=actuator,
            name="Encender",
            command="Power ON",
        )
        ActivationRule.objects.create(
            plate=plate,
            actuator=actuator,
            action=action,
            min_confidence="0.8000",
        )

        response = self.client.post(
            self.url,
            self.valid_payload(),
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 202)
        event = DetectionEvent.objects.get(read_id="read-001")
        self.assertEqual(OutboxItem.objects.filter(detection=event).count(), 1)
        audit = ActivationAudit.objects.get(read_id="read-001")
        self.assertEqual(audit.decision, "action_scheduled")

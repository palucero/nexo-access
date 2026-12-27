import base64
import json
import uuid
from unittest.mock import patch

from django.test import override_settings
from rest_framework.test import APITestCase

from actuators.models import Actuator, TasmotaAction
from audit.models import ActivationAudit, OutboxItem
from ingestion.models import Camera, DetectionEvent, PersonDetectionEvent, V2DetectionEvent
from plates.models import ListVehicles, Vehicle
from rules.models import ActivationRule
from users.models import Person


@override_settings(API_KEY="integration-key")
class V2DetectionTests(APITestCase):
    url = "/api/v2/detections/"

    def payload(self, event_type="license_plate", read_id="read-01"):
        return {
            "schema_version": 1,
            "type": event_type,
            "camera_id": "camera-01",
            "read_id": read_id,
            "timestamp": "2026-12-01T22:42:39.435123Z",
            "value": {
                "vehicle": "",
                "license_plate": "ab-123 cd",
                "person": "",
                "face": [1.0] + [0.0] * 127,
            }[event_type],
            "confidence": 0.9876,
            "relational_id": "object-01",
        }

    def send(self, payload):
        return self.client.post(self.url, payload, format="json", HTTP_APIKEY="integration-key")

    def mobile_payload(self, kind):
        return {
            "type": kind,
            "camera": "camera-mobile",
            "timestamp": 1796164959435,
            "relational_id": str(uuid.uuid4()),
            "confidence": 0.9,
            "image": base64.b64encode(b"\xff\xd8\xfffull-image\xff\xd9").decode(),
            "data": "AB123CD" if kind == "vehicle" else [0.1] * 128,
        }

    def test_mobile_events_use_api_key_and_event_idempotency_key(self):
        payload = self.mobile_payload("vehicle")
        key = str(uuid.uuid4())
        kwargs = {"HTTP_APIKEY": "integration-key", "HTTP_IDEMPOTENCY_KEY": key}
        first = self.client.post(self.url, payload, format="json", **kwargs)
        self.assertEqual(first.status_code, 202)
        event = DetectionEvent.objects.get(read_id=key)
        self.assertEqual(event.type, "vehicle")
        self.assertEqual(event.data, "AB123CD")
        self.assertEqual(event.relational_id, payload["relational_id"])
        self.assertEqual(bytes(event.image), base64.b64decode(payload["image"]))
        self.assertEqual(self.client.post(self.url, payload, format="json", **kwargs).status_code, 200)
        payload["data"] = "XY987ZT"
        self.assertEqual(self.client.post(self.url, payload, format="json", **kwargs).status_code, 409)

    def test_mobile_person_and_vehicle_can_share_relational_id(self):
        vehicle = self.mobile_payload("vehicle")
        person = self.mobile_payload("person")
        person["relational_id"] = vehicle["relational_id"]
        person["embeddingDimension"] = 128
        for payload in (vehicle, person):
            response = self.client.post(
                self.url, payload, format="json", HTTP_APIKEY="integration-key",
                HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
            )
            self.assertEqual(response.status_code, 202)
        self.assertEqual(DetectionEvent.objects.filter(relational_id=vehicle["relational_id"]).count(), 2)

    def test_mobile_requires_idempotency_key_and_valid_data(self):
        payload = self.mobile_payload("vehicle")
        unauthorized = self.client.post(
            self.url, payload, format="json", HTTP_APIKEY="wrong",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertIn(unauthorized.status_code, (401, 403))
        for key in ("", "not-a-uuid"):
            response = self.client.post(
                self.url, payload, format="json", HTTP_APIKEY="integration-key",
                HTTP_IDEMPOTENCY_KEY=key,
            )
            self.assertEqual(response.status_code, 400)
        payload["image"] = "not-base64"
        response = self.client.post(
            self.url, payload, format="json", HTTP_APIKEY="integration-key",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(DetectionEvent.objects.exists())

    def test_api_key_required_and_disabled_when_not_configured(self):
        for key in ("", "wrong"):
            response = self.client.post(
                self.url, self.payload(), format="json", HTTP_APIKEY=key,
            )
            self.assertIn(response.status_code, (401, 403))
        with override_settings(API_KEY=""):
            self.assertIn(self.send(self.payload()).status_code, (401, 403))
        self.assertFalse(V2DetectionEvent.objects.exists())

    def test_plate_processed_by_existing_pipeline(self):
        response = self.send(self.payload())
        self.assertEqual(response.status_code, 202)
        event = DetectionEvent.objects.get(read_id="read-01")
        self.assertEqual(event.data, "AB123CD")
        self.assertTrue(event.valid)
        self.assertEqual(event.timestamp.microsecond, 435123)
        self.assertTrue(ActivationAudit.objects.filter(read_id="read-01").exists())
        self.assertEqual(V2DetectionEvent.objects.get(read_id="read-01").relational_id, "object-01")
        self.assertTrue(Camera.objects.filter(name="camera-01").exists())

    def test_face_processed_without_storing_embedding(self):
        read_id = str(uuid.uuid4())
        payload = self.payload("face", read_id)
        with patch("ingestion.views.best_face_match", return_value=(None, None)) as match:
            response = self.send(payload)
        self.assertEqual(response.status_code, 202)
        match.assert_called_once()
        self.assertTrue(PersonDetectionEvent.objects.filter(event_id=read_id).exists())
        self.assertEqual(V2DetectionEvent.objects.get(read_id=read_id).relational_id, "object-01")
        self.assertNotIn("value", V2DetectionEvent.objects.values().get(read_id=read_id))

    def test_existing_rules_and_face_matching_run_for_v2(self):
        vehicle = Vehicle.objects.create(plate="AB123CD")
        vehicle_list = ListVehicles.objects.create(name="Lista")
        vehicle_list.vehicles.add(vehicle)
        actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        action = TasmotaAction.objects.create(actuator=actuator, name="Abrir", command="Power ON")
        ActivationRule.objects.create(
            vehicle_list=vehicle_list, actuator=actuator, action=action,
            min_confidence="0.8000",
        )
        person = Person.objects.create(
            name="Example", face_embedding=json.dumps([1.0] + [0.0] * 127),
        )
        face_id = str(uuid.uuid4())
        self.assertEqual(self.send(self.payload()).status_code, 202)
        self.assertEqual(self.send(self.payload("face", face_id)).status_code, 202)
        self.assertEqual(OutboxItem.objects.filter(detection__read_id="read-01").count(), 1)
        self.assertEqual(PersonDetectionEvent.objects.get(event_id=face_id).person, person)

    def test_vehicle_and_person_are_saved_and_related_without_placeholder_events(self):
        for event_type in ("vehicle", "person"):
            self.assertEqual(self.send(self.payload(event_type, event_type)).status_code, 202)
        self.assertEqual(V2DetectionEvent.objects.filter(relational_id="object-01").count(), 2)
        self.assertFalse(DetectionEvent.objects.exists())
        self.assertFalse(PersonDetectionEvent.objects.exists())
        self.assertTrue(Camera.objects.filter(name="camera-01").exists())

    def test_duplicate_and_conflict_do_not_reprocess(self):
        payload = self.payload()
        self.assertEqual(self.send(payload).status_code, 202)
        self.assertEqual(self.send(payload).status_code, 200)
        payload["relational_id"] = "different"
        self.assertEqual(self.send(payload).status_code, 409)
        self.assertEqual(ActivationAudit.objects.filter(read_id="read-01").count(), 1)

    def test_rejects_bad_schema_timestamp_types_and_values(self):
        cases = [
            ("schema_version", 2),
            ("timestamp", "2026-12-01T22:42:39+00:00"),
            ("timestamp", "2026-99-01T22:42:39Z"),
            ("type", "other"),
            ("confidence", 2),
            ("relational_id", ""),
            ("value", ""),
        ]
        for field, value in cases:
            payload = self.payload()
            payload[field] = value
            with self.subTest(field=field, value=value):
                self.assertEqual(self.send(payload).status_code, 400)
        for event_type, value in (("face", [0.0] * 128), ("vehicle", "not empty"), ("person", None)):
            payload = self.payload(event_type, str(uuid.uuid4()))
            payload["value"] = value
            self.assertEqual(self.send(payload).status_code, 400)
        self.assertEqual(self.send(self.payload("face", "not-a-uuid")).status_code, 400)
        self.assertFalse(V2DetectionEvent.objects.exists())

    @override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False)
    def test_validation_diagnostics_exclude_sensitive_values(self):
        payload = self.payload("face", str(uuid.uuid4()))
        payload["timestamp"] = "private-timestamp"
        payload["value"] = ["private-vector"]
        payload["image"] = "private-image"
        payload["plate"] = "private-plate"
        payload["token"] = "private-token"

        with self.assertLogs("ingestion.views", level="WARNING") as logs:
            response = self.send(payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["reason_code"], "invalid_payload")
        self.assertEqual(response.data["errors"]["timestamp"], ["invalid"])
        self.assertNotIn("image", response.data["errors"])
        for secret in ("private-timestamp", "private-vector", "private-image", "private-plate", "private-token", "integration-key"):
            self.assertNotIn(secret, str(response.data))
            self.assertNotIn(secret, "\n".join(logs.output))

        payload["timestamp"] = "2026-12-01T22:42:39.435123Z"
        with self.assertLogs("ingestion.views", level="WARNING") as logs:
            response = self.send(payload)
        self.assertEqual(response.data["errors"]["value"], ["invalid"])
        self.assertNotIn("private-vector", str(response.data))
        self.assertNotIn("private-vector", "\n".join(logs.output))

    def test_missing_value_is_reported_without_payload_content(self):
        payload = self.payload("vehicle")
        payload["ignored"] = "private-identification"
        del payload["value"]

        response = self.send(payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["errors"]["value"], ["required"])
        self.assertNotIn("private-identification", str(response.data))

    def test_processing_failure_rolls_back_metadata_and_can_be_retried(self):
        payload = self.payload("face", str(uuid.uuid4()))
        with patch("ingestion.views.best_face_match", side_effect=ValueError):
            self.assertEqual(self.send(payload).status_code, 503)
        self.assertFalse(V2DetectionEvent.objects.exists())
        self.assertFalse(PersonDetectionEvent.objects.exists())
        self.assertEqual(self.send(payload).status_code, 202)

    def test_conflict_with_existing_plate_rolls_back_metadata(self):
        payload = self.payload()
        self.assertEqual(self.send(payload).status_code, 202)
        V2DetectionEvent.objects.all().delete()
        payload["value"] = "XY987ZT"
        self.assertEqual(self.send(payload).status_code, 409)
        self.assertFalse(V2DetectionEvent.objects.exists())
        self.assertEqual(DetectionEvent.objects.get(read_id="read-01").data, "AB123CD")

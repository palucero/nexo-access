import base64
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from actuators.models import Actuator, TasmotaAction
from audit.models import ActivationAudit, OutboxItem
from .models import Camera, DetectionEvent, RejectedDetection
from .serializers import wall_time_to_argentina
from plates.models import ListVehicles, Vehicle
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

    def valid_envelope(self, read_id="read-envelope"):
        return {
            "schema_version": 1,
            "type": "plate_read",
            "source_id": "camera-01",
            "ts": "2026-12-01T22:42:39.435Z",
            "wall_time": "2026-12-01T22:42:39.435Z",
            "read": {
                "schema_version": 1,
                "camera_id": "camera-01",
                "read_id": read_id,
                "plate": " ab-123 cd ",
                "valid": True,
                "confidence": "0.9876",
            },
            "payload": {},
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
        self.assertEqual(event.data, "AB123CD")

    def test_persists_only_full_image_uri_from_legacy_events(self):
        envelope = self.valid_envelope()
        envelope["read"]["plate_image_uri"] = "2026/12/11/camera-01/read-envelope_plate.png"
        envelope["read"]["vehicle_image_uri"] = "2026/12/11/camera-01/read-envelope_vehicle.jpg"
        flat = self.valid_payload()
        flat["plate_image_uri"] = r"data\images\2026\12\11\camera-01\read-001_plate.png"

        for payload in (envelope, flat):
            response = self.client.post(self.url, payload, format="json", **self.auth_headers())
            self.assertEqual(response.status_code, 202)

        event = DetectionEvent.objects.get(read_id="read-envelope")
        self.assertEqual(event.plate_image_uri, "")
        self.assertEqual(event.vehicle_image_uri, envelope["read"]["vehicle_image_uri"])
        self.assertEqual(DetectionEvent.objects.get(read_id="read-001").plate_image_uri, "")

    def mobile_payload(self, kind):
        payload = {
            "type": kind,
            "timestamp": 1796164959435,
            "camera": "camera-01",
            "relational_id": "0f84695b-b972-4a2d-b1ab-f78f25c90504",
            "confidence": 0.9,
            "image": base64.b64encode(b"\xff\xd8\xffimage\xff\xd9").decode(),
        }
        if kind == "person":
            payload.update(data=[0.1] * 128, embeddingDimension=128)
        else:
            payload["data"] = "ab-123 cd"
        return payload

    def test_mobile_vehicle_is_persisted_idempotently_with_full_image(self):
        payload = self.mobile_payload("vehicle")
        for expected_status in (202, 200):
            response = self.client.post(self.url, payload, format="json", **self.auth_headers())
            self.assertEqual(response.status_code, expected_status)
        event = DetectionEvent.objects.get()
        self.assertEqual(event.type, "vehicle")
        self.assertEqual(event.data, "AB123CD")
        self.assertEqual(bytes(event.image), base64.b64decode(payload["image"]))
        payload["image"] = base64.b64encode(b"\xff\xd8\xffother\xff\xd9").decode()
        self.assertEqual(self.client.post(self.url, payload, format="json", **self.auth_headers()).status_code, 409)

    def test_mobile_person_never_evaluates_vehicle_rules(self):
        payload = self.mobile_payload("person")
        response = self.client.post(self.url, payload, format="json", **self.auth_headers())
        self.assertEqual(response.status_code, 202)
        event = DetectionEvent.objects.get()
        self.assertEqual(event.type, "person")
        self.assertEqual(event.data, payload["data"])
        self.assertTrue(event.valid)
        self.assertFalse(ActivationAudit.objects.exists())
        self.assertFalse(OutboxItem.objects.exists())
        self.assertEqual(self.client.post(self.url, payload, format="json", **self.auth_headers()).status_code, 200)
        payload["data"][0] = 0.2
        self.assertEqual(self.client.post(self.url, payload, format="json", **self.auth_headers()).status_code, 409)

    def test_mobile_legacy_identification_fields_remain_compatible(self):
        for kind in ("vehicle", "person"):
            payload = self.mobile_payload(kind)
            payload["relational_id"] = str(uuid4())
            payload["plate" if kind == "vehicle" else "embedding"] = payload.pop("data")
            response = self.client.post(self.url, payload, format="json", **self.auth_headers())
            self.assertEqual(response.status_code, 202)
            event = DetectionEvent.objects.get(read_id=payload["relational_id"])
            self.assertEqual(event.data, "AB123CD" if kind == "vehicle" else payload["embedding"])

    def test_rejects_conflicting_or_wrong_type_identification(self):
        cases = [
            ("vehicle", {"data": "AB123CD", "plate": "ZZ999ZZ"}),
            ("vehicle", {"data": [0.1] * 128}),
            ("person", {"data": "AB123CD"}),
            ("person", {"data": [True] * 128}),
        ]
        for kind, fields in cases:
            with self.subTest(kind=kind, fields=fields):
                payload = self.mobile_payload(kind)
                payload.update(fields)
                response = self.client.post(self.url, payload, format="json", **self.auth_headers())
                self.assertEqual(response.status_code, 400)
        self.assertFalse(DetectionEvent.objects.exists())

    def test_legacy_envelope_accepts_data(self):
        payload = self.valid_envelope()
        payload["type"] = "vehicle"
        payload["read"]["data"] = payload["read"].pop("plate")
        response = self.client.post(self.url, payload, format="json", **self.auth_headers())
        self.assertEqual(response.status_code, 202)
        self.assertEqual(DetectionEvent.objects.get().data, "AB123CD")

    def test_unidentified_mobile_events_are_accepted_as_invalid(self):
        for kind in ("vehicle", "person"):
            for omitted in (True, False):
                with self.subTest(kind=kind, omitted=omitted):
                    payload = self.mobile_payload(kind)
                    payload["relational_id"] = str(uuid4())
                    field = "data"
                    if omitted:
                        payload.pop(field)
                    else:
                        payload[field] = None
                    response = self.client.post(self.url, payload, format="json", **self.auth_headers())
                    self.assertEqual(response.status_code, 202)
                    self.assertFalse(DetectionEvent.objects.get(read_id=payload["relational_id"]).valid)

        self.assertFalse(OutboxItem.objects.exists())
        user = get_user_model().objects.create_user(username="operator", is_staff=True)
        self.client.force_login(user)
        response = self.client.get("/console/recent-events/")
        self.assertContains(response, "Desconocido", count=8)

    def test_legacy_envelope_without_plate_is_unidentified_and_invalid(self):
        payload = self.valid_envelope()
        payload["read"].pop("plate")
        response = self.client.post(self.url, payload, format="json", **self.auth_headers())
        self.assertEqual(response.status_code, 202)
        event = DetectionEvent.objects.get()
        self.assertIsNone(event.data)
        self.assertFalse(event.valid)
        self.assertFalse(OutboxItem.objects.exists())

    def test_invalid_mobile_image_and_embedding_are_rejected(self):
        for field, value in (("image", "not-base64"), ("data", [0.1] * 127)):
            payload = self.mobile_payload("person")
            payload[field] = value
            response = self.client.post(self.url, payload, format="json", **self.auth_headers())
            self.assertEqual(response.status_code, 400)
        self.assertFalse(DetectionEvent.objects.exists())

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

    def test_conflicting_payload_for_duplicate_read_id_returns_conflict(self):
        first_payload = self.valid_payload()
        second_payload = self.valid_payload()
        second_payload["plate"] = "XY 987 ZT"

        first = self.client.post(
            self.url,
            first_payload,
            format="json",
            **self.auth_headers(),
        )
        second = self.client.post(
            self.url,
            second_payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 409)
        event = DetectionEvent.objects.get(read_id="read-001")
        self.assertEqual(event.data, "AB123CD")
        self.assertEqual(DetectionEvent.objects.count(), 1)

    def test_accepts_envelope_and_converts_wall_time_to_argentina(self):
        self.assertEqual(
            wall_time_to_argentina("2026-12-01T22:42:39.435Z"),
            "2026-12-01T19:42:39.435",
        )

        response = self.client.post(
            self.url,
            self.valid_envelope(),
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 202)
        event = DetectionEvent.objects.get(read_id="read-envelope")
        argentina_time = event.timestamp.astimezone(
            ZoneInfo("America/Argentina/Buenos_Aires")
        )
        self.assertEqual(
            argentina_time.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3],
            "2026-12-01T19:42:39.435",
        )
        self.assertEqual(event.camera_id, "camera-01")
        self.assertEqual(event.data, "AB123CD")

    def test_duplicate_envelope_read_id_is_idempotent(self):
        payload = self.valid_envelope()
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
        self.assertEqual(
            DetectionEvent.objects.filter(read_id="read-envelope").count(),
            1,
        )

    def test_rejects_envelope_when_camera_does_not_match_source(self):
        payload = self.valid_envelope()
        payload["read"]["camera_id"] = "camera-02"

        response = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(DetectionEvent.objects.exists())

    def test_rejects_envelope_wall_time_without_utc_z(self):
        payload = self.valid_envelope()
        payload["wall_time"] = "2026-12-01T22:42:39.435+00:00"

        response = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(DetectionEvent.objects.exists())

    def test_ignores_non_read_envelope_events_without_side_effects(self):
        for event_type in (
            "plate_session_closed",
            "camera_up",
            "camera_down",
        ):
            with self.subTest(event_type=event_type):
                response = self.client.post(
                    self.url,
                    {"type": event_type},
                    format="json",
                    **self.auth_headers(),
                )
                self.assertEqual(response.status_code, 200)

        self.assertFalse(DetectionEvent.objects.exists())
        self.assertFalse(RejectedDetection.objects.exists())
        self.assertFalse(OutboxItem.objects.exists())
        self.assertFalse(ActivationAudit.objects.exists())

    def test_registers_each_camera_name_once(self):
        for read_id in ("read-a", "read-b"):
            self.client.post(
                self.url,
                self.valid_payload(read_id),
                format="json",
                **self.auth_headers(),
            )
        self.client.post(
            self.url,
            {"type": "camera_up", "source_id": "camera-02"},
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(
            sorted(Camera.objects.values_list("name", flat=True)),
            ["camera-01", "camera-02"],
        )

    def test_rejected_event_does_not_register_camera(self):
        payload = self.valid_payload()
        payload["confidence"] = "2"

        self.client.post(self.url, payload, format="json", **self.auth_headers())

        self.assertFalse(Camera.objects.exists())

    def test_rule_with_camera_only_applies_to_that_camera(self):
        vehicle = Vehicle.objects.create(plate="AB123CD")
        vehicle_list = ListVehicles.objects.create(name="Lista")
        vehicle_list.vehicles.add(vehicle)
        actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        action = TasmotaAction.objects.create(
            actuator=actuator, name="Abrir", command="Power ON"
        )
        other_camera = Camera.objects.create(name="camera-02")
        ActivationRule.objects.create(
            vehicle_list=vehicle_list,
            actuator=actuator,
            action=action,
            camera=other_camera,
        )

        self.client.post(
            self.url,
            self.valid_payload(),
            format="json",
            **self.auth_headers(),
        )

        self.assertFalse(OutboxItem.objects.exists())

    def test_ignored_non_read_event_still_requires_bearer_authentication(self):
        response = self.client.post(
            self.url,
            {"type": "camera_up"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(DetectionEvent.objects.exists())
        self.assertFalse(RejectedDetection.objects.exists())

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

    @override_settings(DEBUG=True)
    def test_local_rejection_log_has_safe_event_details(self):
        payload = self.valid_payload(read_id="read-local-log")
        payload["timestamp"] = "invalid-timestamp"

        with self.assertLogs("ingestion.views", level="DEBUG") as log_context:
            response = self.client.post(
                self.url,
                payload,
                format="json",
                **self.auth_headers(),
            )

        log_output = "\n".join(log_context.output)
        self.assertEqual(response.status_code, 400)
        self.assertIn("read-local-log", log_output)
        self.assertIn("invalid-timestamp", log_output)
        self.assertIn("plate_present", log_output)
        self.assertNotIn("ab-123 cd", log_output)
        self.assertNotIn("test-integration-token", log_output)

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

    def test_rounds_high_precision_confidence_half_up(self):
        payload = self.valid_payload(read_id="read-precision")
        payload["confidence"] = "0.99977997938791"

        response = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 202)
        event = DetectionEvent.objects.get(read_id="read-precision")
        self.assertEqual(event.confidence, Decimal("0.9998"))

    def test_rejects_confidence_above_one_before_rounding(self):
        payload = self.valid_payload(read_id="read-over-one")
        payload["confidence"] = "1.00001"

        response = self.client.post(
            self.url,
            payload,
            format="json",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(DetectionEvent.objects.exists())

    def test_matching_rule_schedules_exactly_one_outbox_item(self):
        vehicle = Vehicle.objects.create(plate="AB123CD")
        vehicle_list = ListVehicles.objects.create(name="Lista de ingreso")
        vehicle_list.vehicles.add(vehicle)
        actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        action = TasmotaAction.objects.create(
            actuator=actuator,
            name="Encender",
            command="Power ON",
        )
        ActivationRule.objects.create(
            vehicle_list=vehicle_list,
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


class DetectionDataMigrationTests(TransactionTestCase):
    def test_existing_plate_is_migrated_to_data(self):
        executor = MigrationExecutor(connection)
        executor.migrate([("ingestion", "0004_detection_type_and_image")])
        old_apps = executor.loader.project_state(
            [("ingestion", "0004_detection_type_and_image")]
        ).apps
        OldEvent = old_apps.get_model("ingestion", "DetectionEvent")
        for read_id, plate in (("identified", "AB123CD"), ("unknown", "")):
            OldEvent.objects.create(
                schema_version=1,
                camera_id="camera-01",
                read_id=read_id,
                timestamp=timezone.now(),
                plate=plate,
                valid=bool(plate),
                confidence="0.9",
            )

        executor = MigrationExecutor(connection)
        executor.migrate([("ingestion", "0005_detection_data")])
        new_apps = executor.loader.project_state(
            [("ingestion", "0005_detection_data")]
        ).apps
        NewEvent = new_apps.get_model("ingestion", "DetectionEvent")
        self.assertEqual(NewEvent.objects.get(read_id="identified").data, "AB123CD")
        self.assertIsNone(NewEvent.objects.get(read_id="unknown").data)
        executor = MigrationExecutor(connection)
        executor.migrate([("ingestion", "0004_detection_type_and_image")])
        old_apps = executor.loader.project_state(
            [("ingestion", "0004_detection_type_and_image")]
        ).apps
        OldEvent = old_apps.get_model("ingestion", "DetectionEvent")
        self.assertEqual(OldEvent.objects.get(read_id="identified").plate, "AB123CD")
        self.assertEqual(OldEvent.objects.get(read_id="unknown").plate, "")
        MigrationExecutor(connection).migrate([("ingestion", "0007_detectionevent_relational_id")])

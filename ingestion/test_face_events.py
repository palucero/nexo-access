import json
import math
import uuid
from decimal import Decimal
from typing import Any
from unittest.mock import patch

from django.test import override_settings
from rest_framework.response import Response
from rest_framework.test import APITestCase

from config.models import SystemParameters
from ingestion.face_matching import rounded_similarity
from ingestion.models import Camera, DetectionEvent, PersonDetectionEvent, RejectedDetection
from ingestion.serializers import PersonDetectionEventSerializer
from users.models import Person


@override_settings(
    NEXO_INTEGRATION_BEARER_TOKEN="test-integration-token",
    NEXO_FACE_MATCH_MIN_SIMILARITY=0.8,
)
class PersonDetectionTests(APITestCase):
    url = "/api/detections/"

    def payload(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "type": "person_face_detected",
            "event_id": str(uuid.uuid4()),
            "camera_id": "face-camera",
            "timestamp": "2026-12-01T22:42:39.435Z",
            "face_embedding": [1.0] + [0.0] * 127,
            "person_image_uri": "person.jpg",
            "face_image_uri": "face.jpg",
        }

    def person(self, values: list[float], person_id: uuid.UUID | None = None) -> Person:
        return Person.objects.create(
            id=person_id or uuid.uuid4(),
            name="Example",
            face_embedding=json.dumps(values),
        )

    def send(self, payload: dict[str, Any]) -> Response:
        return self.client.post(
            self.url, payload, format="json",
            HTTP_AUTHORIZATION="Bearer test-integration-token",
        )

    def test_requires_bearer_authentication(self) -> None:
        response = self.client.post(self.url, self.payload(), format="json")
        self.assertIn(response.status_code, (401, 403))
        response = self.client.post(
            self.url, self.payload(), format="json",
            HTTP_AUTHORIZATION="Bearer incorrect",
        )
        self.assertIn(response.status_code, (401, 403))
        self.assertFalse(PersonDetectionEvent.objects.exists())

    def test_best_match_persisted_without_embedding_and_camera_registered(self) -> None:
        payload = self.payload()
        self.person([0.6, 0.8] + [0.0] * 126)
        expected = self.person([1.0] + [0.0] * 127)
        response = self.send(payload)
        self.assertEqual(response.status_code, 202)
        event = PersonDetectionEvent.objects.get(event_id=payload["event_id"])
        self.assertEqual(event.person, expected)
        self.assertEqual(event.similarity, Decimal("1.0000"))
        self.assertEqual(event.timestamp.isoformat(), "2026-12-01T22:42:39.435000+00:00")
        self.assertEqual(event.person_image_uri, "person.jpg")
        self.assertEqual(event.face_image_uri, "face.jpg")
        self.assertTrue(Camera.objects.filter(name="face-camera").exists())
        self.assertNotIn(
            "face_embedding", {field.name for field in event._meta.get_fields()}
        )

    def test_unknown_without_people_or_below_threshold_and_configurable_threshold(self) -> None:
        empty = self.payload()
        self.assertEqual(self.send(empty).status_code, 202)
        event = PersonDetectionEvent.objects.get(event_id=empty["event_id"])
        self.assertIsNone(event.person)
        self.assertIsNone(event.similarity)

        person = self.person([0.6, 0.8] + [0.0] * 126)
        unknown = self.payload()
        self.assertEqual(self.send(unknown).status_code, 202)
        event = PersonDetectionEvent.objects.get(event_id=unknown["event_id"])
        self.assertIsNone(event.person)
        self.assertEqual(event.similarity, Decimal("0.6000"))
        with override_settings(NEXO_FACE_MATCH_MIN_SIMILARITY=0.6):
            matched = self.payload()
            self.assertEqual(self.send(matched).status_code, 202)
        self.assertEqual(
            PersonDetectionEvent.objects.get(event_id=matched["event_id"]).person,
            person,
        )

    def test_threshold_uses_unrounded_similarity_and_rounding_is_half_up(self) -> None:
        cosine = 0.79996
        self.person([cosine, math.sqrt(1 - cosine * cosine)] + [0.0] * 126)
        payload = self.payload()
        self.assertEqual(self.send(payload).status_code, 202)
        event = PersonDetectionEvent.objects.get(event_id=payload["event_id"])
        self.assertIsNone(event.person)
        self.assertEqual(event.similarity, Decimal("0.8000"))
        self.assertEqual(rounded_similarity(Decimal("0.12345")), Decimal("0.1235"))
        self.assertEqual(rounded_similarity(Decimal("-0.12345")), Decimal("-0.1235"))

    @override_settings(API_KEY="test-key")
    def test_saved_threshold_applies_to_new_events_in_both_endpoints(self) -> None:
        person = self.person([0.6, 0.8] + [0.0] * 126)
        SystemParameters.objects.create(
            face_match_min_similarity=Decimal("0.7000"), recent_events_page_size=8,
        )
        first = self.payload()
        self.assertEqual(self.send(first).status_code, 202)
        self.assertIsNone(PersonDetectionEvent.objects.get(event_id=first["event_id"]).person)

        SystemParameters.objects.filter(pk=1).update(face_match_min_similarity=Decimal("0.5000"))
        next_id = str(uuid.uuid4())
        response = self.client.post(
            "/api/v2/detections/",
            {
                "schema_version": 1,
                "type": "face",
                "read_id": next_id,
                "camera_id": "face-camera",
                "timestamp": "2026-12-01T22:42:39.435Z",
                "value": [1.0] + [0.0] * 127,
                "confidence": 0.9,
                "relational_id": "person-01",
            },
            format="json", HTTP_APIKEY="test-key",
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(PersonDetectionEvent.objects.get(event_id=next_id).person, person)
        self.assertIsNone(PersonDetectionEvent.objects.get(event_id=first["event_id"]).person)

    def test_equal_best_score_chooses_smallest_uuid(self) -> None:
        vector = [1.0] + [0.0] * 127
        self.person(vector, uuid.UUID(int=2))
        expected = self.person(vector, uuid.UUID(int=1))
        payload = self.payload()
        self.assertEqual(self.send(payload).status_code, 202)
        self.assertEqual(
            PersonDetectionEvent.objects.get(event_id=payload["event_id"]).person,
            expected,
        )

    def test_rejects_invalid_vectors_without_recording_or_logging_them(self) -> None:
        cases = [
            [], [0.0] * 128, [1.0] * 127, [1.0] * 129,
            ["123456789.123456789"] * 128, [True] * 128, None,
        ]
        for vector in cases:
            with self.subTest(vector_type=type(vector).__name__, length=len(vector) if isinstance(vector, list) else None):
                payload = self.payload()
                payload["face_embedding"] = vector
                with self.assertLogs("ingestion.views", level="WARNING") as logs:
                    response = self.send(payload)
                self.assertEqual(response.status_code, 400)
                rejected = RejectedDetection.objects.get(read_id=payload["event_id"])
                self.assertEqual(rejected.reason_code, "invalid_payload")
                self.assertNotIn("123456789.123456789", str(logs.output))
                self.assertNotIn("face_embedding", str(response.data))
        self.assertFalse(PersonDetectionEvent.objects.exists())
        self.assertNotIn(
            "face_embedding", {field.name for field in RejectedDetection._meta.get_fields()}
        )

    def test_rejects_nonfinite_and_non_numeric_vectors(self) -> None:
        for value in (float("nan"), float("inf"), float("-inf"), "1", True):
            payload = self.payload()
            payload["face_embedding"][0] = value
            serializer = PersonDetectionEventSerializer(data=payload)
            self.assertFalse(serializer.is_valid())

    def test_nonfinite_json_number_is_rejected_at_endpoint(self) -> None:
        payload = self.payload()
        body = json.dumps(payload).replace("1.0, 0.0", "1e999, 0.0", 1)
        response = self.client.post(
            self.url, body, content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-integration-token",
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(RejectedDetection.objects.filter(read_id=payload["event_id"]).exists())
        self.assertFalse(PersonDetectionEvent.objects.exists())

    @override_settings(DEBUG=True)
    def test_valid_vector_not_in_persisted_event_or_logs(self) -> None:
        payload = self.payload()
        payload["face_embedding"][0] = 123456789.123456
        with patch("ingestion.views.logger") as logger:
            response = self.send(payload)
        self.assertEqual(response.status_code, 202)
        event_data = PersonDetectionEvent.objects.values().get(event_id=payload["event_id"])
        self.assertNotIn("123456789.123456", str(event_data))
        self.assertNotIn("123456789.123456", str(logger.mock_calls))
        self.assertNotIn("123456789.123456", str(response.data))

    def test_requires_utc_z_timestamp_and_flat_payload(self) -> None:
        for timestamp in ("2026-12-01T22:42:39+00:00", "not-a-date", "2026-12-01"):
            payload = self.payload()
            payload["timestamp"] = timestamp
            self.assertEqual(self.send(payload).status_code, 400)
            self.assertTrue(
                RejectedDetection.objects.filter(
                    read_id=payload["event_id"], reason_code="invalid_payload"
                ).exists()
            )

    def test_rejects_bad_uuid_schema_and_missing_required_fields(self) -> None:
        for field, value in (
            ("event_id", "not-a-uuid"),
            ("schema_version", 2),
            ("camera_id", ""),
            ("face_embedding", None),
        ):
            payload = self.payload()
            payload[field] = value
            response = self.send(payload)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.data["reason_code"], "invalid_payload")
            self.assertTrue(
                RejectedDetection.objects.filter(read_id=payload["event_id"]).exists()
            )
        self.assertFalse(PersonDetectionEvent.objects.exists())

    def test_duplicate_validated_before_lookup_and_not_reprocessed(self) -> None:
        payload = self.payload()
        self.assertEqual(self.send(payload).status_code, 202)
        payload["camera_id"] = "different-camera"
        with patch("ingestion.views.best_face_match") as match:
            self.assertEqual(self.send(payload).status_code, 200)
            match.assert_not_called()
        self.assertFalse(Camera.objects.filter(name="different-camera").exists())
        payload["face_embedding"] = [0.0] * 128
        self.assertEqual(self.send(payload).status_code, 400)
        self.assertTrue(RejectedDetection.objects.filter(read_id=payload["event_id"]).exists())
        self.assertEqual(PersonDetectionEvent.objects.count(), 1)

    def test_invalid_registered_vector_rolls_back_event_and_camera(self) -> None:
        for vector in ([0.0] * 128, [1.0] * 127, [float("nan")] * 128):
            with self.subTest(length=len(vector)):
                person = self.person(vector)
                payload = self.payload()
                self.assertEqual(self.send(payload).status_code, 503)
                self.assertFalse(PersonDetectionEvent.objects.exists())
                self.assertFalse(Camera.objects.filter(name="face-camera").exists())
                person.delete()

    def test_delete_person_preserves_event(self) -> None:
        person = self.person([1.0] + [0.0] * 127)
        payload = self.payload()
        self.assertEqual(self.send(payload).status_code, 202)
        person.delete()
        self.assertIsNone(
            PersonDetectionEvent.objects.get(event_id=payload["event_id"]).person
        )

    def test_existing_plate_event_still_works(self) -> None:
        payload = {
            "schema_version": 1,
            "camera_id": "plate-camera",
            "read_id": "plate-read",
            "timestamp": "2026-12-01T19:42:39.435-03:00",
            "plate": "AB 123 CD",
            "valid": True,
            "confidence": "0.9876",
        }
        self.assertEqual(self.send(payload).status_code, 202)
        self.assertEqual(self.send(payload).status_code, 200)
        self.assertEqual(DetectionEvent.objects.get(read_id="plate-read").plate, "AB123CD")

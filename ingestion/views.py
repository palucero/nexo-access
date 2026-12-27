import logging
import re
from typing import Any

from cryptography.fernet import InvalidToken
from django.conf import settings
from django.db import DatabaseError, transaction
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from config.models import SystemParameters
from .authentication import ApiKeyPermission, BearerIntegrationPermission
from .face_matching import best_face_match, rounded_similarity
from .models import Camera, DetectionEvent, PersonDetectionEvent, RejectedDetection, V2DetectionEvent
from .serializers import (
    DetectionEventSerializer, MobileDetectionSerializer, MobileEventSerializer,
    PersonDetectionEventSerializer, V2DetectionEventSerializer,
)
from rules.services import evaluate_detection


logger = logging.getLogger(__name__)

IGNORED_EVENT_TYPES = {
    "plate_session_closed",
    "camera_up",
    "camera_down",
}


class DetectionEventView(APIView):
    permission_classes = [BearerIntegrationPermission]

    def post(self, request):
        event_type = (
            request.data.get("type") if isinstance(request.data, dict) else None
        )
        if event_type == "person_face_detected":
            return self._receive_person_event(request.data)
        if (
            isinstance(event_type, str)
            and event_type in IGNORED_EVENT_TYPES
        ):
            self._register_camera(
                request.data.get("source_id") or request.data.get("camera_id")
            )
            return Response(
                {"detail": "event ignored"},
                status=status.HTTP_200_OK,
            )

        source = request.data
        if isinstance(request.data, dict) and isinstance(
            request.data.get("read"), dict
        ):
            source = request.data["read"]
        read_id = (
            source.get("read_id") or source.get("relational_id")
            if isinstance(source, dict) else None
        )
        camera_id = (
            source.get("camera_id") or source.get("camera")
            if isinstance(source, dict) else None
        )

        if settings.DEBUG:
            logger.debug(
                "Incoming detection event (sensitive values excluded): %s",
                self._safe_event_summary(request.data),
            )

        serializer = DetectionEventSerializer(data=request.data)
        if not serializer.is_valid():
            reason_code = "invalid_payload"
            if "schema_version" in serializer.errors:
                reason_code = "unsupported_schema"
            elif "timestamp" in serializer.errors:
                reason_code = "invalid_timestamp"

            with transaction.atomic():
                RejectedDetection.objects.create(
                    read_id=self._safe_identifier(read_id),
                    camera_id=self._safe_identifier(camera_id),
                    reason_code=reason_code,
                )
            logger.warning(
                "Rejected detection event",
                extra={
                    "read_id": self._safe_identifier(read_id),
                    "reason_code": reason_code,
                },
            )
            if settings.DEBUG:
                logger.debug(
                    "Detection validation details: reason_code=%s errors=%s",
                    reason_code,
                    self._safe_validation_errors(serializer.errors),
                )
            return Response(
                {"detail": "event rejected", "reason_code": reason_code},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return self._persist_plate_event(serializer.validated_data)

    def _persist_plate_event(self, data):
        try:
            with transaction.atomic():
                self._register_camera(data["camera_id"])
                event, created = DetectionEvent.objects.get_or_create(
                    read_id=data["read_id"],
                    defaults={
                        "type": data["type"],
                        "schema_version": data["schema_version"],
                        "camera_id": data["camera_id"],
                        "relational_id": data.get("relational_id", ""),
                        "timestamp": data["timestamp"],
                        "data": data["data"],
                        "valid": data["valid"],
                        "confidence": data["confidence"],
                        "vehicle_image_uri": data.get("vehicle_image_uri") or "",
                        "image": data.get("image"),
                    },
                )
                if created and event.type == DetectionEvent.Type.VEHICLE:
                    evaluate_detection(event)
        except DatabaseError:
            logger.exception(
                "Failed to persist detection event",
                extra={"read_id": self._safe_identifier(data["read_id"])},
            )
            return Response(
                {"detail": "event could not be persisted"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not created:
            if any(
                getattr(event, field) != data[field]
                for field in (
                    "schema_version",
                    "type",
                    "camera_id",
                    "timestamp",
                    "data",
                    "valid",
                    "confidence",
                )
            ) or (
                "relational_id" in data and event.relational_id != data["relational_id"]
            ) or ("image" in data and bytes(event.image or b"") != data["image"]):
                logger.warning(
                    "Conflicting detection payload for existing read_id",
                    extra={
                        "read_id": self._safe_identifier(event.read_id),
                        "reason_code": "idempotency_conflict",
                    },
                )
                return Response(
                    {"detail": "read_id already exists with different event data"},
                    status=status.HTTP_409_CONFLICT,
                )
            if settings.DEBUG:
                logger.debug(
                    "Detection event is an idempotent duplicate: read_id=%s",
                    self._safe_identifier(event.read_id),
                )
            return Response(
                {"detail": "event already received", "read_id": event.read_id},
                status=status.HTTP_200_OK,
            )
        return Response(
            {"detail": "event received", "read_id": event.read_id},
            status=status.HTTP_202_ACCEPTED,
        )

    def _receive_person_event(self, payload: dict[str, Any]) -> Response:
        serializer = PersonDetectionEventSerializer(data=payload)
        if not serializer.is_valid():
            try:
                RejectedDetection.objects.create(
                    read_id=self._safe_identifier(payload.get("event_id")),
                    camera_id=self._safe_identifier(payload.get("camera_id")),
                    reason_code="invalid_payload",
                )
            except DatabaseError:
                logger.error("Failed to persist rejected face event")
                return Response(
                    {"detail": "event could not be persisted"},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            logger.warning("Rejected face event")
            return Response(
                {"detail": "event rejected", "reason_code": "invalid_payload"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return self._persist_person_event(serializer.validated_data)

    def _persist_person_event(self, data):
        try:
            with transaction.atomic():
                event, created = PersonDetectionEvent.objects.get_or_create(
                    event_id=data["event_id"],
                    defaults={
                        "camera_id": data["camera_id"],
                        "timestamp": data["timestamp"],
                        "person_image_uri": data.get("person_image_uri"),
                    },
                )
                if created:
                    person, similarity = best_face_match(data["face_embedding"])
                    if similarity is not None:
                        event.similarity = rounded_similarity(similarity)
                        if similarity >= float(SystemParameters.current().face_match_min_similarity):
                            event.person = person
                    event.save(update_fields=["person", "similarity"])
                    self._register_camera(data["camera_id"])
        except (DatabaseError, InvalidToken, ValueError, UnicodeDecodeError):
            logger.error(
                "Failed to process face event",
                extra={"event_id": str(data["event_id"])},
            )
            return Response(
                {"detail": "event could not be processed"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not created:
            return Response(
                {"detail": "event already received", "event_id": str(event.event_id)},
                status=status.HTTP_200_OK,
            )
        return Response(
            {"detail": "event received", "event_id": str(event.event_id)},
            status=status.HTTP_202_ACCEPTED,
        )

    @staticmethod
    def _safe_identifier(value):
        if not isinstance(value, str):
            return ""
        return "".join(character for character in value if character.isprintable())[:128]

    @classmethod
    def _register_camera(cls, name):
        name = cls._safe_identifier(name).strip()
        if name:
            Camera.objects.get_or_create(name=name)

    @classmethod
    def _safe_event_summary(cls, data):
        if not isinstance(data, dict):
            return {"body_type": type(data).__name__}

        source = data
        if isinstance(data.get("read"), dict):
            source = data["read"]

        timestamp = (
            data.get("wall_time")
            or data.get("timestamp")
            or data.get("ts")
        )
        if not isinstance(timestamp, str):
            timestamp = ""

        confidence = source.get("confidence")
        if isinstance(confidence, (int, float)):
            confidence_summary = str(confidence)[:16]
        elif isinstance(confidence, str) and re.fullmatch(
            r"-?\d+(?:\.\d+)?",
            confidence,
        ):
            confidence_summary = confidence[:16]
        else:
            confidence_summary = "invalid_or_missing"

        return {
            "type": cls._safe_identifier(data.get("type")),
            "schema_version": data.get("schema_version"),
            "source_id": cls._safe_identifier(data.get("source_id")),
            "camera_id": cls._safe_identifier(source.get("camera_id")),
            "read_id": cls._safe_identifier(source.get("read_id")),
            "timestamp": cls._safe_identifier(timestamp),
            "valid": source.get("valid")
            if isinstance(source.get("valid"), bool)
            else "invalid_or_missing",
            "confidence": confidence_summary,
            "plate_present": "plate" in source,
            "payload_keys": sorted(data.get("payload", {}).keys())
            if isinstance(data.get("payload"), dict)
            else [],
        }

    @classmethod
    def _safe_validation_errors(cls, errors):
        if isinstance(errors, dict):
            return {
                str(field): cls._safe_validation_errors(details)
                for field, details in errors.items()
            }
        if isinstance(errors, (list, tuple)):
            return [cls._safe_validation_errors(detail) for detail in errors]
        return getattr(errors, "code", "invalid")


class V2DetectionEventView(DetectionEventView):
    authentication_classes = []
    permission_classes = [ApiKeyPermission]

    def post(self, request):
        payload = request.data if isinstance(request.data, dict) else {}
        mobile = "camera" in payload or (
            "image" in payload and "schema_version" not in payload and "value" not in payload
        )
        serializer = (MobileEventSerializer if mobile else V2DetectionEventSerializer)(
            data=request.data
        )
        if not serializer.is_valid():
            allowed = set(serializer.fields) | set(MobileDetectionSerializer().fields)
            return self._reject_invalid(request, serializer.errors, allowed)

        data = serializer.validated_data
        if mobile:
            try:
                data["read_id"] = str(serializers.UUIDField().run_validation(
                    request.headers.get("Idempotency-Key")
                ))
            except serializers.ValidationError as error:
                return self._reject_invalid(
                    request, {"Idempotency-Key": error.detail}, {"Idempotency-Key"}
                )
            return self._persist_plate_event(data)

        fields = {
            "schema_version": data["schema_version"],
            "type": data["type"],
            "camera_id": data["camera_id"],
            "timestamp": data["timestamp"],
            "confidence": data["confidence"],
            "relational_id": data["relational_id"],
            "plate": data["value"] if data["type"] == "license_plate" else "",
        }
        try:
            with transaction.atomic():
                event, created = V2DetectionEvent.objects.get_or_create(
                    read_id=data["read_id"], defaults=fields,
                )
                if not created:
                    if any(getattr(event, key) != value for key, value in fields.items()):
                        return Response(
                            {"detail": "read_id already exists with different event data"},
                            status=status.HTTP_409_CONFLICT,
                        )
                    return Response(
                        {"detail": "event already received", "read_id": event.read_id},
                        status=status.HTTP_200_OK,
                    )

                if data["type"] == "license_plate":
                    response = self._persist_plate_event({
                        "schema_version": data["schema_version"],
                        "type": "vehicle",
                        "camera_id": data["camera_id"],
                        "read_id": data["read_id"],
                        "timestamp": data["timestamp"],
                        "data": data["value"],
                        "valid": True,
                        "confidence": data["confidence"],
                    })
                elif data["type"] == "face":
                    response = self._persist_person_event({
                        "event_id": data["read_id"],
                        "camera_id": data["camera_id"],
                        "timestamp": data["timestamp"],
                        "face_embedding": data["value"],
                    })
                else:
                    self._register_camera(data["camera_id"])
                    response = Response(
                        {"detail": "event received", "read_id": data["read_id"]},
                        status=status.HTTP_202_ACCEPTED,
                    )
                if response.status_code >= 400:
                    transaction.set_rollback(True)
                return response
        except DatabaseError:
            logger.exception("Failed to persist v2 detection event")
            return Response(
                {"detail": "event could not be persisted"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    def _reject_invalid(self, request, validation_errors, allowed_fields):
        payload = request.data if isinstance(request.data, dict) else {}
        try:
            RejectedDetection.objects.create(
                read_id=self._safe_identifier(payload.get("read_id")),
                camera_id=self._safe_identifier(payload.get("camera_id") or payload.get("camera")),
                reason_code="invalid_payload",
            )
        except DatabaseError:
            logger.error("Failed to persist rejected detection")
            return Response(
                {"detail": "event could not be persisted"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        errors = self._safe_validation_errors({
            field: details
            for field, details in validation_errors.items()
            if field in allowed_fields or field == "non_field_errors"
        })
        logger.warning("Rejected v2 detection event: validation=%s", errors)
        return Response(
            {"detail": "event rejected", "reason_code": "invalid_payload", "errors": errors},
            status=status.HTTP_400_BAD_REQUEST,
        )

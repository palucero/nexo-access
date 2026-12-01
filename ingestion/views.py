import logging

from django.db import DatabaseError, transaction
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .authentication import BearerIntegrationPermission
from .models import DetectionEvent, RejectedDetection
from .serializers import DetectionEventSerializer
from rules.services import evaluate_detection


logger = logging.getLogger(__name__)


class DetectionEventView(APIView):
    permission_classes = [BearerIntegrationPermission]

    def post(self, request):
        read_id = (
            request.data.get("read_id")
            if isinstance(request.data, dict)
            else None
        )
        camera_id = (
            request.data.get("camera_id")
            if isinstance(request.data, dict)
            else None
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
            return Response(
                {"detail": "event rejected", "reason_code": reason_code},
                status=status.HTTP_400_BAD_REQUEST,
            )

        data = serializer.validated_data
        try:
            with transaction.atomic():
                event, created = DetectionEvent.objects.get_or_create(
                    read_id=data["read_id"],
                    defaults={
                        "schema_version": data["schema_version"],
                        "camera_id": data["camera_id"],
                        "timestamp": data["timestamp"],
                        "plate": data["plate"],
                        "valid": data["valid"],
                        "confidence": data["confidence"],
                    },
                )
                if created:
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
            return Response(
                {"detail": "event already received", "read_id": event.read_id},
                status=status.HTTP_200_OK,
            )
        return Response(
            {"detail": "event received", "read_id": event.read_id},
            status=status.HTTP_202_ACCEPTED,
        )

    @staticmethod
    def _safe_identifier(value):
        if not isinstance(value, str):
            return ""
        return value[:128]

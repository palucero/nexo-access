import math
import re
from datetime import datetime
from decimal import Decimal, DecimalException, ROUND_HALF_UP, localcontext
from typing import Any
from zoneinfo import ZoneInfo

from django.utils.dateparse import parse_datetime
from django.utils.timezone import make_aware
from rest_framework import serializers


PLATE_PATTERN = re.compile(r"[A-Z0-9]")
ARGENTINA_TIMEZONE = ZoneInfo("America/Argentina/Buenos_Aires")
SUPPORTED_SCHEMA_VERSION = 1
LOCAL_TIMESTAMP_PATTERN = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}"
)
WALL_TIME_PATTERN = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z"
)


class ConfidenceField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(max_digits=None, decimal_places=None, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if value < Decimal("0") or value > Decimal("1"):
            raise serializers.ValidationError(
                "confidence must be between 0 and 1"
            )

        with localcontext() as context:
            context.prec = max(5, len(value.as_tuple().digits) + 1)
            try:
                return value.quantize(
                    Decimal("0.0001"),
                    rounding=ROUND_HALF_UP,
                )
            except DecimalException as error:
                raise serializers.ValidationError(
                    "confidence cannot be represented at four decimal places"
                ) from error


def normalize_plate(value):
    normalized = "".join(PLATE_PATTERN.findall(value.upper()))
    if not normalized:
        raise serializers.ValidationError("plate must contain letters or numbers")
    if len(normalized) > 15:
        raise serializers.ValidationError("plate exceeds the maximum length")
    return normalized


class DetectionEnvelopeSerializer(serializers.Serializer):
    schema_version = serializers.IntegerField()
    type = serializers.ChoiceField(choices=("plate_read",))
    source_id = serializers.CharField(max_length=128, allow_blank=False)
    ts = serializers.CharField()
    wall_time = serializers.CharField()
    read = serializers.DictField()
    payload = serializers.JSONField()

    def validate_schema_version(self, value):
        if value != SUPPORTED_SCHEMA_VERSION:
            raise serializers.ValidationError("unsupported schema version")
        return value


def wall_time_to_argentina(value):
    if not WALL_TIME_PATTERN.fullmatch(value):
        raise serializers.ValidationError(
            "wall_time must be an ISO UTC timestamp ending in Z"
        )
    parsed = parse_datetime(value)
    if parsed is None:
        raise serializers.ValidationError("invalid wall_time")
    local_time = parsed.astimezone(ARGENTINA_TIMEZONE)
    return local_time.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]


class DetectionEventSerializer(serializers.Serializer):
    schema_version = serializers.IntegerField()
    camera_id = serializers.CharField(max_length=128, allow_blank=False)
    read_id = serializers.CharField(max_length=128, allow_blank=False)
    timestamp = serializers.CharField()
    plate = serializers.CharField(max_length=64, allow_blank=False)
    valid = serializers.BooleanField()
    confidence = ConfidenceField()
    plate_image_uri = serializers.CharField(max_length=1024, required=False, allow_blank=True, allow_null=True)
    vehicle_image_uri = serializers.CharField(max_length=1024, required=False, allow_blank=True, allow_null=True)

    def to_internal_value(self, data):
        if isinstance(data, dict) and "type" in data:
            envelope = DetectionEnvelopeSerializer(data=data)
            if not envelope.is_valid():
                raise serializers.ValidationError(envelope.errors)

            envelope_data = envelope.validated_data
            read = envelope_data["read"]
            try:
                timestamp = wall_time_to_argentina(envelope_data["wall_time"])
            except serializers.ValidationError as error:
                raise serializers.ValidationError(
                    {"timestamp": error.detail}
                ) from error

            normalized = {
                "schema_version": read.get("schema_version"),
                "camera_id": read.get("camera_id"),
                "read_id": read.get("read_id"),
                "timestamp": timestamp,
                "plate": read.get("plate"),
                "valid": read.get("valid"),
                "confidence": read.get("confidence"),
                "plate_image_uri": read.get("plate_image_uri"),
                "vehicle_image_uri": read.get("vehicle_image_uri"),
            }
            validated = super().to_internal_value(normalized)
            if validated["camera_id"] != envelope_data["source_id"]:
                raise serializers.ValidationError(
                    {"camera_id": "must match source_id"}
                )
            return validated

        return super().to_internal_value(data)

    def validate_schema_version(self, value):
        if value != SUPPORTED_SCHEMA_VERSION:
            raise serializers.ValidationError("unsupported schema version")
        return value

    def validate_timestamp(self, value):
        if LOCAL_TIMESTAMP_PATTERN.fullmatch(value):
            parsed = parse_datetime(value)
            if parsed is None:
                raise serializers.ValidationError("invalid timestamp")
            return make_aware(parsed, ARGENTINA_TIMEZONE)

        if not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}-03:00",
            value,
        ):
            raise serializers.ValidationError(
                "timestamp must use UTC-3 with milliseconds"
            )
        parsed = parse_datetime(value)
        if parsed is None:
            raise serializers.ValidationError("invalid timestamp")
        return parsed

    def validate_plate(self, value):
        return normalize_plate(value)

    def validate_confidence(self, value):
        if value < Decimal("0") or value > Decimal("1"):
            raise serializers.ValidationError("confidence must be between 0 and 1")
        return value


def face_vector(value: Any) -> list[float]:
    """Validate and scale a face vector without overflowing its norm."""
    if not isinstance(value, list) or len(value) != 128:
        raise ValueError("invalid face vector")
    numbers = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("invalid face vector")
        try:
            number = float(item)
        except OverflowError as error:
            raise ValueError("invalid face vector") from error
        if not math.isfinite(number):
            raise ValueError("invalid face vector")
        numbers.append(number)
    scale = max(abs(number) for number in numbers)
    if scale == 0:
        raise ValueError("invalid face vector")
    power_of_two = math.ldexp(1.0, math.frexp(scale)[1] - 1)
    return [number / power_of_two for number in numbers]


class FaceVectorField(serializers.Field):
    def to_internal_value(self, data: Any) -> list[float]:
        try:
            return face_vector(data)
        except ValueError as error:
            raise serializers.ValidationError("invalid face vector") from error


class PersonDetectionEventSerializer(serializers.Serializer):
    schema_version = serializers.IntegerField()
    type = serializers.ChoiceField(choices=("person_face_detected",))
    event_id = serializers.UUIDField()
    camera_id = serializers.CharField(max_length=128, allow_blank=False)
    timestamp = serializers.CharField()
    face_embedding = FaceVectorField()
    person_image_uri = serializers.CharField(
        max_length=1024, required=False, allow_blank=True, allow_null=True
    )
    face_image_uri = serializers.CharField(
        max_length=1024, required=False, allow_blank=True, allow_null=True
    )

    def validate_schema_version(self, value: int) -> int:
        if value != SUPPORTED_SCHEMA_VERSION:
            raise serializers.ValidationError("unsupported schema version")
        return value

    def validate_timestamp(self, value: str) -> datetime:
        if not value.endswith("Z") or "T" not in value:
            raise serializers.ValidationError("timestamp must be ISO UTC ending in Z")
        try:
            parsed = parse_datetime(value)
        except ValueError as error:
            raise serializers.ValidationError("invalid timestamp") from error
        if parsed is None or parsed.utcoffset() is None:
            raise serializers.ValidationError("invalid timestamp")
        return parsed


class V2DetectionEventSerializer(serializers.Serializer):
    schema_version = serializers.IntegerField()
    type = serializers.ChoiceField(choices=("vehicle", "license_plate", "person", "face"))
    camera_id = serializers.CharField(max_length=128, allow_blank=False)
    read_id = serializers.CharField(max_length=128, allow_blank=False)
    timestamp = serializers.CharField()
    value = serializers.JSONField()
    confidence = ConfidenceField()
    relational_id = serializers.CharField(max_length=128, allow_blank=False)

    def validate_schema_version(self, value):
        if value != SUPPORTED_SCHEMA_VERSION:
            raise serializers.ValidationError("unsupported schema version")
        return value

    def validate_timestamp(self, value):
        return PersonDetectionEventSerializer().validate_timestamp(value)

    def validate(self, data):
        event_type = data["type"]
        value = data["value"]
        if event_type == "face":
            data["value"] = FaceVectorField().run_validation(value)
            data["read_id"] = str(serializers.UUIDField().run_validation(data["read_id"]))
        elif event_type == "license_plate":
            if not isinstance(value, str) or not value or len(value) > 64:
                raise serializers.ValidationError({"value": "invalid plate"})
            data["value"] = normalize_plate(value)
        elif value != "" or not isinstance(value, str):
            raise serializers.ValidationError({"value": "must be an empty string"})
        return data

import base64
import binascii
import math
import re
from datetime import datetime, timedelta, timezone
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


def normalize_detection_data(kind, value):
    if value is None:
        return None
    if kind == "vehicle":
        if not isinstance(value, str) or len(value) > 64:
            raise serializers.ValidationError({"data": "expected a plate string"})
        if not value:
            return None
        return normalize_plate(value)
    if kind == "person":
        if value == []:
            return None
        if (
            not isinstance(value, list)
            or len(value) != 128
            or any(
                isinstance(item, bool)
                or not isinstance(item, (int, float))
                or (isinstance(item, float) and not math.isfinite(item))
                or (isinstance(item, int) and abs(item) > 10**308)
                for item in value
            )
        ):
            raise serializers.ValidationError({"data": "expected 128 finite numbers"})
        return value
    raise serializers.ValidationError({"type": "unsupported detection type"})


def extract_detection_data(source, kind):
    legacy_key = "embedding" if kind == "person" else "plate"
    if "data" in source:
        value = normalize_detection_data(kind, source["data"])
        if legacy_key in source and value != normalize_detection_data(kind, source[legacy_key]):
            raise serializers.ValidationError({"data": f"conflicts with {legacy_key}"})
        return value
    return normalize_detection_data(kind, source.get(legacy_key))


class DetectionEnvelopeSerializer(serializers.Serializer):
    schema_version = serializers.IntegerField()
    type = serializers.ChoiceField(choices=("plate_read", "vehicle"))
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
    type = serializers.ChoiceField(choices=("vehicle", "person"), default="vehicle")
    schema_version = serializers.IntegerField()
    camera_id = serializers.CharField(max_length=128, allow_blank=False)
    read_id = serializers.CharField(max_length=128, allow_blank=False)
    timestamp = serializers.CharField()
    data = serializers.JSONField(required=False, allow_null=True, default=None)
    valid = serializers.BooleanField()
    confidence = ConfidenceField()
    vehicle_image_uri = serializers.CharField(max_length=1024, required=False, allow_blank=True, allow_null=True)

    def _mobile_event(self, data):
        mobile = MobileDetectionSerializer(data=data)
        mobile.is_valid(raise_exception=True)
        source = mobile.validated_data
        try:
            timestamp = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(
                milliseconds=source["timestamp"]
            )
        except OverflowError as error:
            raise serializers.ValidationError({"timestamp": "invalid timestamp"}) from error
        normalized = {
            "type": source["type"],
            "schema_version": SUPPORTED_SCHEMA_VERSION,
            "camera_id": source["camera"],
            "read_id": str(source["relational_id"]),
            "timestamp": timestamp.astimezone(ARGENTINA_TIMEZONE).strftime(
                "%Y-%m-%dT%H:%M:%S.%f"
            )[:-3],
            "data": source["data"],
            "valid": bool(source["data"]),
            "confidence": source["confidence"],
        }
        validated = super().to_internal_value(normalized)
        validated["relational_id"] = str(source["relational_id"])
        validated["image"] = source["image"]
        return validated

    def to_internal_value(self, data):
        if isinstance(data, dict) and "relational_id" in data:
            return self._mobile_event(data)
        if isinstance(data, dict) and "type" in data and "read" in data:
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
                "type": "vehicle",
                "schema_version": read.get("schema_version"),
                "camera_id": read.get("camera_id"),
                "read_id": read.get("read_id"),
                "timestamp": timestamp,
                "data": extract_detection_data(read, "vehicle"),
                "valid": read.get("valid"),
                "confidence": read.get("confidence"),
                "vehicle_image_uri": read.get("vehicle_image_uri"),
            }
            validated = super().to_internal_value(normalized)
            if validated["camera_id"] != envelope_data["source_id"]:
                raise serializers.ValidationError(
                    {"camera_id": "must match source_id"}
                )
            return validated

        if isinstance(data, dict) and data.get("type") == "person":
            raise serializers.ValidationError({"type": "person requires the mobile event format"})
        if isinstance(data, dict) and data.get("type", "vehicle") == "vehicle":
            data = dict(data)
            data["data"] = extract_detection_data(data, "vehicle")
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

    def validate_confidence(self, value):
        if value < Decimal("0") or value > Decimal("1"):
            raise serializers.ValidationError("confidence must be between 0 and 1")
        return value

    def validate(self, attrs):
        attrs["data"] = normalize_detection_data(attrs["type"], attrs["data"])
        if not attrs["data"]:
            attrs["valid"] = False
        return attrs


class MobileDetectionSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=("vehicle", "person"))
    timestamp = serializers.IntegerField(min_value=0)
    camera = serializers.CharField(max_length=128, allow_blank=False)
    relational_id = serializers.UUIDField()
    confidence = ConfidenceField()
    image = serializers.CharField(trim_whitespace=False)
    data = serializers.JSONField(required=False, allow_null=True)
    plate = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True, default="")
    embedding = serializers.ListField(
        child=serializers.FloatField(), required=False, allow_empty=True, allow_null=True
    )
    embeddingDimension = serializers.IntegerField(required=False)

    def validate_image(self, value):
        if len(value) > 32 * 1024 * 1024:
            raise serializers.ValidationError("image exceeds the maximum size")
        try:
            image = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error) as error:
            raise serializers.ValidationError("image must be base64") from error
        if not image.startswith(b"\xff\xd8\xff") or not image.endswith(b"\xff\xd9"):
            raise serializers.ValidationError("image must be JPEG")
        return image

    def validate(self, attrs):
        kind = attrs["type"]
        if kind == "person" and attrs["plate"]:
            raise serializers.ValidationError({"plate": "not applicable to person"})
        if kind == "vehicle" and attrs.get("embedding"):
            raise serializers.ValidationError({"embedding": "not applicable to vehicle"})
        # A defaulted legacy field must not conflict with the new field.
        if kind == "vehicle" and not attrs["plate"] and "plate" not in self.initial_data:
            attrs.pop("plate")
        attrs["data"] = extract_detection_data(attrs, kind)
        if (
            kind == "person"
            and attrs["data"]
            and "embeddingDimension" in attrs
            and attrs["embeddingDimension"] != 128
        ):
            raise serializers.ValidationError({"embeddingDimension": "expected 128"})
        return attrs


class MobileEventSerializer(DetectionEventSerializer):
    def to_internal_value(self, data):
        return self._mobile_event(data)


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
            try:
                data["value"] = FaceVectorField().run_validation(value)
            except serializers.ValidationError as error:
                raise serializers.ValidationError({"value": error.detail}) from error
            try:
                data["read_id"] = str(serializers.UUIDField().run_validation(data["read_id"]))
            except serializers.ValidationError as error:
                raise serializers.ValidationError({"read_id": error.detail}) from error
        elif event_type == "license_plate":
            if not isinstance(value, str) or not value or len(value) > 64:
                raise serializers.ValidationError({"value": "invalid plate"})
            data["value"] = normalize_plate(value)
        elif value != "" or not isinstance(value, str):
            raise serializers.ValidationError({"value": "must be an empty string"})
        return data

import re
from decimal import Decimal

from django.utils.dateparse import parse_datetime
from rest_framework import serializers


PLATE_PATTERN = re.compile(r"[A-Z0-9]")
SUPPORTED_SCHEMA_VERSION = 1


def normalize_plate(value):
    normalized = "".join(PLATE_PATTERN.findall(value.upper()))
    if not normalized:
        raise serializers.ValidationError("plate must contain letters or numbers")
    if len(normalized) > 15:
        raise serializers.ValidationError("plate exceeds the maximum length")
    return normalized


class DetectionEventSerializer(serializers.Serializer):
    schema_version = serializers.IntegerField()
    camera_id = serializers.CharField(max_length=128, allow_blank=False)
    read_id = serializers.CharField(max_length=128, allow_blank=False)
    timestamp = serializers.CharField()
    plate = serializers.CharField(max_length=64, allow_blank=False)
    valid = serializers.BooleanField()
    confidence = serializers.DecimalField(max_digits=5, decimal_places=4)

    def validate_schema_version(self, value):
        if value != SUPPORTED_SCHEMA_VERSION:
            raise serializers.ValidationError("unsupported schema version")
        return value

    def validate_timestamp(self, value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}-03:00", value):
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

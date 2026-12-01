from rest_framework import serializers

from .models import Plate, normalize_plate


class PlateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plate
        fields = ["id", "plate", "active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_plate(self, value):
        normalized = normalize_plate(value)
        if not normalized:
            raise serializers.ValidationError("plate must contain letters or numbers")
        if len(normalized) > 15:
            raise serializers.ValidationError("plate exceeds the maximum length")
        return normalized

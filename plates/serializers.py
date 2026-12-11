from rest_framework import serializers

from .models import ListVehicles, Vehicle, normalize_plate


class VehicleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vehicle
        fields = [
            "id",
            "plate",
            "make",
            "model",
            "color",
            "active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_plate(self, value):
        normalized = normalize_plate(value)
        if not normalized:
            raise serializers.ValidationError("plate must contain letters or numbers")
        if len(normalized) > 15:
            raise serializers.ValidationError("plate exceeds the maximum length")
        return normalized


class ListVehiclesSerializer(serializers.ModelSerializer):
    class Meta:
        model = ListVehicles
        fields = ["id", "name", "vehicles"]
        read_only_fields = ["id"]

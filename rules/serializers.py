from rest_framework import serializers

from .models import ActivationRule


class ActivationRuleSerializer(serializers.ModelSerializer):
    runImmediately = serializers.BooleanField(
        source="run_immediately",
        required=False,
        default=True,
    )

    class Meta:
        model = ActivationRule
        fields = [
            "id",
            "vehicle_list",
            "actuator",
            "action",
            "camera",
            "runImmediately",
            "min_confidence",
            "active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        actuator = attrs.get("actuator", getattr(self.instance, "actuator", None))
        action = attrs.get("action", getattr(self.instance, "action", None))
        if actuator is None or action is None:
            raise serializers.ValidationError("actuator and action are required")
        if action.actuator_id != actuator.id:
            raise serializers.ValidationError(
                {"action": "action must belong to the selected actuator"}
            )
        return attrs

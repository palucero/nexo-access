import ipaddress

from rest_framework import serializers

from .models import Actuator, TasmotaAction


class TasmotaActionSerializer(serializers.ModelSerializer):
    class Meta:
        model = TasmotaAction
        fields = ["id", "name", "command"]
        read_only_fields = ["id"]

    def validate_command(self, value):
        if not value or not value.strip():
            raise serializers.ValidationError("command cannot be empty")
        if "\r" in value or "\n" in value:
            raise serializers.ValidationError("command cannot contain line breaks")
        return value


class TasmotaActionCrudSerializer(TasmotaActionSerializer):
    actuator = serializers.PrimaryKeyRelatedField(
        queryset=Actuator.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta(TasmotaActionSerializer.Meta):
        fields = ["id", "actuator", "name", "command"]
        validators = []


class ActuatorSerializer(serializers.ModelSerializer):
    actions = TasmotaActionSerializer(many=True, required=False)
    password = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    class Meta:
        model = Actuator
        fields = [
            "id",
            "name",
            "ip",
            "user",
            "password",
            "active",
            "actions",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_ip(self, value):
        try:
            address = ipaddress.ip_address(value)
        except ValueError as exc:
            raise serializers.ValidationError("ip must be a valid IP address") from exc
        if not address.is_private:
            raise serializers.ValidationError(
                "ip must be an isolated local network address"
            )
        return str(address)

    def create(self, validated_data):
        actions = validated_data.pop("actions", [])
        actuator = Actuator.objects.create(**validated_data)
        for action in actions:
            TasmotaAction.objects.create(actuator=actuator, **action)
        return actuator

    def update(self, instance, validated_data):
        actions = validated_data.pop("actions", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()

        if actions is not None:
            instance.actions.all().delete()
            for action_data in actions:
                TasmotaAction.objects.create(
                    actuator=instance,
                    name=action_data["name"],
                    command=action_data["command"],
                )
        return instance

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from actuators.models import Actuator, TasmotaAction
from plates.models import Plate


class ActivationRuleCrudTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username="admin",
            email="admin@example.local",
            password="test-password",
        )
        self.client.force_authenticate(self.user)
        self.plate = Plate.objects.create(plate="AB123CD")
        self.actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        self.action = TasmotaAction.objects.create(
            actuator=self.actuator,
            name="Encender",
            command="Power ON",
        )
        self.other_actuator = Actuator.objects.create(
            name="Otro",
            ip="192.168.1.44",
        )

    def test_create_rule_with_threshold(self):
        response = self.client.post(
            "/api/rules/",
            {
                "plate": self.plate.id,
                "actuator": self.actuator.id,
                "action": self.action.id,
                "min_confidence": "0.8500",
                "active": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

    def test_reject_action_from_different_actuator(self):
        response = self.client.post(
            "/api/rules/",
            {
                "plate": self.plate.id,
                "actuator": self.other_actuator.id,
                "action": self.action.id,
                "min_confidence": "0.8500",
                "active": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

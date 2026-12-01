from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from .models import Actuator


class ActuatorCrudTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username="admin",
            email="admin@example.local",
            password="test-password",
        )
        self.client.force_authenticate(self.user)

    def test_create_actuator_with_actions(self):
        response = self.client.post(
            "/api/actuators/",
            {
                "name": "Porton",
                "ip": "192.168.1.43",
                "user": "admin",
                "password": "12345678",
                "active": True,
                "actions": [
                    {"name": "Encender", "command": "Power ON"},
                    {"name": "Apagar", "command": "Power OFF"},
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        actuator = Actuator.objects.get(name="Porton")
        self.assertEqual(actuator.password, "12345678")
        self.assertEqual(actuator.actions.count(), 2)
        self.assertNotIn("password", response.data)

    def test_reject_public_ip(self):
        response = self.client.post(
            "/api/actuators/",
            {
                "name": "Public",
                "ip": "8.8.8.8",
                "active": True,
                "actions": [],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

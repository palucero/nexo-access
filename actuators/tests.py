from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from .models import Actuator, TasmotaAction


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

    def test_create_actuator_without_actions(self):
        response = self.client.post(
            "/api/actuators/",
            {
                "name": "Porton sin acciones",
                "ip": "192.168.1.44",
                "active": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        actuator = Actuator.objects.get(name="Porton sin acciones")
        self.assertEqual(actuator.actions.count(), 0)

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

    def test_crud_action_for_actuator(self):
        actuator = Actuator.objects.create(
            name="Porton",
            ip="192.168.1.43",
        )

        create = self.client.post(
            "/api/actuators/actions/",
            {
                "actuator": actuator.id,
                "name": "Abrir",
                "command": "Power ON",
            },
            format="json",
        )
        self.assertEqual(create.status_code, 201)

        action = TasmotaAction.objects.get(actuator=actuator)
        update = self.client.patch(
            f"/api/actuators/actions/{action.id}/",
            {"command": "Power OFF"},
            format="json",
        )
        self.assertEqual(update.status_code, 200)
        action.refresh_from_db()
        self.assertEqual(action.command, "Power OFF")

        delete = self.client.delete(
            f"/api/actuators/actions/{action.id}/",
        )
        self.assertEqual(delete.status_code, 204)
        self.assertFalse(TasmotaAction.objects.filter(actuator=actuator).exists())

    def test_create_unassigned_action_and_later_assign_it(self):
        actuator = Actuator.objects.create(
            name="Porton",
            ip="192.168.1.43",
        )

        response = self.client.post(
            "/api/actuators/actions/",
            {"name": "Abrir", "command": "Power ON"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        action = TasmotaAction.objects.get(name="Abrir")
        self.assertIsNone(action.actuator)

        update = self.client.patch(
            f"/api/actuators/actions/{action.id}/",
            {"actuator": actuator.id},
            format="json",
        )
        self.assertEqual(update.status_code, 200)
        action.refresh_from_db()
        self.assertEqual(action.actuator_id, actuator.id)

    def test_actuator_list_page_links_to_action_creation(self):
        response = self.client.get(
            "/api/actuators/",
            HTTP_ACCEPT="text/html",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="/api/actuators/actions/"')
        self.assertContains(response, "Crear Action")

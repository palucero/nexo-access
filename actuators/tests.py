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

    def test_actuator_html_list_renders_crud_table_and_masks_password(self):
        actuator = Actuator.objects.create(
            name="Porton",
            ip="192.168.1.43",
            user="admin",
            password="secret-device-password",
        )
        TasmotaAction.objects.create(
            actuator=actuator,
            name="Encender",
            command="Power ON",
        )
        self.client.force_login(self.user)

        response = self.client.get(
            "/api/actuators/",
            HTTP_ACCEPT="text/html",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nuevo actuador")
        self.assertContains(response, "Porton")
        self.assertContains(response, "Acciones configuradas")
        self.assertContains(response, "********")
        self.assertContains(response, "Encender")
        self.assertContains(
            response,
            f'href="/console/actuators/{actuator.id}/edit/"',
        )
        self.assertContains(
            response,
            f'href="/console/actuators/{actuator.id}/delete/"',
        )
        self.assertContains(response, 'href="/api/actuators/actions/"')
        self.assertNotContains(response, "secret-device-password")

    def test_action_html_list_renders_crud_table_and_shared_navigation(self):
        actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        action = TasmotaAction.objects.create(
            actuator=actuator,
            name="Encender",
            command="Power ON",
        )
        self.client.force_login(self.user)

        response = self.client.get(
            "/api/actuators/actions/",
            HTTP_ACCEPT="text/html",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Acciones</h1>")
        self.assertContains(response, "Nueva acción")
        self.assertContains(response, "Power ON")
        self.assertContains(response, "Porton")
        self.assertContains(response, f'href="/console/actions/{action.id}/edit/"')
        self.assertContains(
            response,
            f'href="/console/actions/{action.id}/delete/"',
        )
        self.assertContains(response, "Nexo Access")
        self.assertContains(response, 'href="/api/actuators/">Actuadores</a>')
        self.assertContains(response, 'href="/console/rules/">Reglas</a>')

    def test_action_detail_browsable_page_uses_spanish_name(self):
        action = TasmotaAction.objects.create(
            name="Encender",
            command="Power ON",
        )

        response = self.client.get(
            f"/api/actuators/actions/{action.id}/",
            HTTP_ACCEPT="text/html",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Acciones</h1>")

    def test_json_accept_header_keeps_actuator_api_response(self):
        for accept_header in ("application/json", "*/*"):
            with self.subTest(accept=accept_header):
                response = self.client.get(
                    "/api/actuators/",
                    HTTP_ACCEPT=accept_header,
                )

                self.assertEqual(response.status_code, 200)
                self.assertIsInstance(response.data, list)

    def test_console_creates_actuator_and_action(self):
        self.client.force_login(self.user)

        actuator_response = self.client.post(
            "/console/actuators/new/",
            {
                "name": "Porton",
                "ip": "192.168.1.43",
                "user": "admin",
                "password": "device-password",
                "active": "on",
            },
        )
        actuator = Actuator.objects.get(name="Porton")
        action_response = self.client.post(
            "/console/actions/new/",
            {
                "actuator": str(actuator.id),
                "name": "Encender",
                "command": "Power ON",
            },
        )

        self.assertRedirects(actuator_response, "/console/actuators/")
        self.assertRedirects(action_response, "/console/actions/")
        actuator.refresh_from_db()
        self.assertEqual(actuator.password, "device-password")
        self.assertTrue(
            TasmotaAction.objects.filter(
                actuator=actuator,
                name="Encender",
                command="Power ON",
            ).exists()
        )

    def test_console_rejects_line_breaks_in_action_commands(self):
        actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        self.client.force_login(self.user)

        response = self.client.post(
            "/console/actions/new/",
            {
                "actuator": str(actuator.id),
                "name": "Comando inválido",
                "command": "Power ON\nPower OFF",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "El comando no puede contener saltos de línea.")
        self.assertFalse(TasmotaAction.objects.exists())

    def test_blank_password_preserves_secret_and_explicit_checkbox_clears_it(self):
        actuator = Actuator.objects.create(
            name="Porton",
            ip="192.168.1.43",
            password="secret-device-password",
        )
        self.client.force_login(self.user)
        edit_url = f"/console/actuators/{actuator.id}/edit/"

        edit_page = self.client.get(edit_url)
        self.assertContains(edit_page, "********")
        self.assertNotContains(edit_page, "secret-device-password")

        response = self.client.post(
            edit_url,
            {
                "name": actuator.name,
                "ip": actuator.ip,
                "user": "",
                "password": "",
                "active": "on",
            },
        )

        self.assertRedirects(response, "/console/actuators/")
        actuator.refresh_from_db()
        self.assertEqual(actuator.password, "secret-device-password")

        response = self.client.post(
            edit_url,
            {
                "name": actuator.name,
                "ip": actuator.ip,
                "user": "",
                "password": "",
                "clear_password": "on",
                "active": "on",
            },
        )

        self.assertRedirects(response, "/console/actuators/")
        actuator.refresh_from_db()
        self.assertEqual(actuator.password, "")

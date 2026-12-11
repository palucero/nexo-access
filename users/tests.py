from django.contrib.auth.models import User
from django.test import TestCase

from actuators.models import Actuator, TasmotaAction
from ingestion.models import DetectionEvent
from plates.models import ListVehicles, Vehicle
from rules.models import ActivationRule


class ConsoleViewTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="operator",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(self.staff)

    def test_dashboard_requires_staff(self):
        self.client.logout()

        response = self.client.get("/")

        self.assertRedirects(
            response,
            "/admin/login/?next=/",
            fetch_redirect_response=False,
        )

    def test_dashboard_renders_vehicle_data_without_read_id(self):
        Vehicle.objects.create(
            plate="AB123CD",
            make="Toyota",
            model="Corolla",
            color="Gris",
        )
        DetectionEvent.objects.create(
            schema_version=1,
            camera_id="camera-01",
            read_id="read-ui-01",
            timestamp="2026-12-01T19:42:39.435-03:00",
            plate="AB123CD",
            valid=True,
            confidence="0.9000",
        )

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        for value in ("AB123CD", "Toyota", "Corolla", "Gris"):
            self.assertContains(response, value)
        self.assertNotContains(response, "read-ui-01")
        self.assertNotContains(response, "Read ID")
        self.assertNotContains(response, "Patentes omitidas por privacidad")

        content = response.content.decode()
        headings = (
            "Recibida",
            "Cámara",
            "Patente",
            "Válida",
            "Confianza",
            "Marca",
            "Modelo",
            "Color",
        )
        positions = [content.index(f"<th>{heading}</th>") for heading in headings]
        self.assertEqual(positions, sorted(positions))

    def test_create_vehicle_normalizes_plate_and_optional_metadata(self):
        response = self.client.post(
            "/console/vehicles/new/",
            {"plate": " ab-123 cd ", "make": "", "model": "", "color": "", "active": "on"},
        )

        self.assertRedirects(response, "/console/vehicles/")
        vehicle = Vehicle.objects.get()
        self.assertEqual(vehicle.plate, "AB123CD")
        self.assertEqual(vehicle.make, "")

    def test_create_list_and_rule_with_run_immediately(self):
        vehicle = Vehicle.objects.create(plate="AB123CD")
        actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        action = TasmotaAction.objects.create(
            actuator=actuator,
            name="Encender",
            command="Power ON",
        )

        list_response = self.client.post(
            "/console/lists/new/",
            {"name": "Residentes", "vehicles": [str(vehicle.id)]},
        )
        vehicle_list = ListVehicles.objects.get(name="Residentes")

        rule_response = self.client.post(
            "/console/rules/new/",
            {
                "vehicle_list": str(vehicle_list.id),
                "actuator": str(actuator.id),
                "action": str(action.id),
                "min_confidence": "0.8500",
                "run_immediately": "on",
                "active": "on",
            },
        )

        self.assertRedirects(list_response, "/console/lists/")
        self.assertRedirects(rule_response, "/console/rules/")
        rule = ActivationRule.objects.get()
        self.assertEqual(rule.vehicle_list_id, vehicle_list.id)
        self.assertTrue(rule.run_immediately)

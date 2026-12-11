from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from .models import ListVehicles, Vehicle


class PlateCrudTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username="admin",
            email="admin@example.local",
            password="test-password",
        )
        self.client.force_authenticate(self.user)

    def test_create_normalizes_and_rejects_duplicate(self):
        first = self.client.post(
            "/api/vehicles/",
            {"plate": " ab-123 cd ", "active": True},
            format="json",
        )
        duplicate = self.client.post(
            "/api/vehicles/",
            {"plate": "AB123CD", "active": True},
            format="json",
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(Vehicle.objects.get().plate, "AB123CD")
        self.assertEqual(duplicate.status_code, 400)

    def test_create_list_of_vehicles(self):
        vehicle = Vehicle.objects.create(
            plate="AB123CD",
            make="Toyota",
            model="Corolla",
            color="White",
        )

        response = self.client.post(
            "/api/list-vehicles/",
            {"name": "Residents", "vehicles": [vehicle.id]},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        vehicle_list = ListVehicles.objects.get(name="Residents")
        self.assertEqual(list(vehicle_list.vehicles.values_list("id", flat=True)), [vehicle.id])

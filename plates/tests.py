from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from .models import Plate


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
            "/api/plates/",
            {"plate": " ab-123 cd ", "active": True},
            format="json",
        )
        duplicate = self.client.post(
            "/api/plates/",
            {"plate": "AB123CD", "active": True},
            format="json",
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(Plate.objects.get().plate, "AB123CD")
        self.assertEqual(duplicate.status_code, 400)

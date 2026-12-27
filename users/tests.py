from django.contrib.auth.models import User
from django.conf import settings
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.test import override_settings
from django.test.client import encode_multipart
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.http import HttpResponse
from django.utils import timezone
from unittest.mock import MagicMock, patch
import asyncio
import json
import re
import struct
import uuid
import zlib

from asgiref.sync import async_to_sync
import cv2
import numpy as np

from actuators.models import Actuator, TasmotaAction
from ingestion.models import DetectionEvent, PersonDetectionEvent
from plates.models import ListVehicles, Vehicle
from rules.models import ActivationRule
from users.models import Person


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

    def test_shared_navigation_has_two_levels_in_requested_order(self):
        expected = """
        <nav aria-label="Navegación principal">
          <a href="/console/vehicles/">Vehículos</a>
          <a href="/console/persons/">Persona</a>
          <a href="/console/lists/">Listas</a>
          <details class="nav-dropdown">
            <summary>Configuración</summary>
            <div class="nav-dropdown-menu">
              <a href="/console/cameras/">Cámaras</a>
              <a href="/api/actuators/">Actuadores</a>
              <a href="/api/actuators/actions/">Acciones</a>
              <a href="/console/rules/">Reglas</a>
              <a href="/console/parameters/">Parametrización</a>
            </div>
          </details>
        </nav>
        """
        for path in ("/", "/api/actuators/"):
            with self.subTest(path=path):
                response = self.client.get(path, HTTP_ACCEPT="text/html")
                self.assertEqual(response.status_code, 200)
                nav = re.search(
                    r'<nav aria-label="Navegación principal">.*?</nav>',
                    response.content.decode(), re.DOTALL,
                )
                self.assertIsNotNone(nav)
                self.assertHTMLEqual(nav.group(), expected)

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
            data="AB123CD",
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
            "Fecha",
            "Cámara",
            "Tipo",
            "Identificación",
            "Válida",
            "Confianza",
            "Lista",
            "Acción",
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


@override_settings(SECURE_SSL_REDIRECT=False, FILE_UPLOAD_MAX_MEMORY_SIZE=0)
class PersonRegistrationTests(TestCase):
    def setUp(self) -> None:
        self.staff = User.objects.create_user(
            username="face-operator", password="test-password", is_staff=True
        )
        self.other = User.objects.create_user(
            username="face-visitor", password="test-password"
        )
        self.client.force_login(self.staff)
        canvas = np.zeros((64, 64, 3), dtype=np.uint8)
        cv2.putText(canvas, "X", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 1)
        ok, image = cv2.imencode(".png", canvas)
        self.assertTrue(ok)
        self.image = image.tobytes()

    def _post(self, data: bytes | None = None) -> HttpResponse:
        return self.client.post(
            "/console/persons/new/",
            {
                "name": "Persona de prueba",
                "photo": SimpleUploadedFile(
                    "photo.png", data if data is not None else self.image, "image/png"
                ),
            },
        )

    def test_person_list_navigation_and_actions(self) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        response = self.client.get("/console/persons/")
        self.assertContains(response, 'href="/console/persons/">Persona</a>')
        self.assertContains(response, 'href="/console/persons/new/">Registrar</a>')
        self.assertContains(response, "Ana")
        self.assertContains(response, f"/console/persons/{person.pk}/edit/")
        self.assertContains(response, f"/console/persons/{person.pk}/delete/")
        self.assertNotContains(response, person.face_embedding)

    def test_edit_name_preserves_embedding_without_processing_photo(self) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        with patch("users.views.cv2.FaceDetectorYN") as detector:
            response = self.client.post(f"/console/persons/{person.pk}/edit/", {"name": "Eva"})
        self.assertRedirects(response, "/console/persons/")
        person.refresh_from_db()
        self.assertEqual(person.name, "Eva")
        self.assertEqual(json.loads(person.face_embedding), [1.0] * 128)
        detector.create.assert_not_called()

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_edit_photo_updates_vector_in_memory(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        detector_class.create.return_value.detect.return_value = (
            1, np.zeros((1, 15), dtype=np.float32)
        )
        recognizer_class.create.return_value.feature.return_value = np.full(
            (1, 128), 2, dtype=np.float32
        )
        with patch(
            "django.core.files.uploadhandler.TemporaryUploadedFile",
            side_effect=AssertionError("Se intentó crear un archivo temporal"),
        ):
            response = self.client.post(f"/console/persons/{person.pk}/edit/", {
                "name": "Eva",
                "photo": SimpleUploadedFile("photo.png", self.image, "image/png"),
            })
        self.assertRedirects(response, "/console/persons/")
        person.refresh_from_db()
        self.assertEqual(person.name, "Eva")
        self.assertEqual(json.loads(person.face_embedding), [2.0] * 128)

    def test_invalid_replacement_does_not_change_person(self) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        response = self.client.post(f"/console/persons/{person.pk}/edit/", {
            "name": "Eva", "photo": SimpleUploadedFile("bad.png", b"invalid", "image/png"),
        })
        self.assertContains(response, "La foto debe ser JPEG o PNG.")
        person.refresh_from_db()
        self.assertEqual(person.name, "Ana")
        self.assertEqual(json.loads(person.face_embedding), [1.0] * 128)

    @patch("users.views.cv2.FaceDetectorYN")
    def test_replacement_without_exactly_one_face_does_not_change_person(
        self, detector_class: MagicMock
    ) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        for faces in (None, np.zeros((2, 15), dtype=np.float32)):
            with self.subTest(count=None if faces is None else len(faces)):
                detector_class.create.return_value.detect.return_value = (1, faces)
                response = self.client.post(f"/console/persons/{person.pk}/edit/", {
                    "name": "Eva",
                    "photo": SimpleUploadedFile("photo.png", self.image, "image/png"),
                })
                self.assertContains(response, "exactamente un rostro")
                person.refresh_from_db()
                self.assertEqual(person.name, "Ana")
                self.assertEqual(json.loads(person.face_embedding), [1.0] * 128)

    def test_delete_requires_confirmation_and_preserves_history(self) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        event = PersonDetectionEvent.objects.create(
            event_id=uuid.uuid4(), camera_id="camera", timestamp=timezone.now(), person=person,
        )
        url = f"/console/persons/{person.pk}/delete/"
        self.assertContains(self.client.get(url), "eventos históricos")
        self.assertTrue(Person.objects.filter(pk=person.pk).exists())
        self.assertRedirects(self.client.post(url), "/console/persons/")
        event.refresh_from_db()
        self.assertIsNone(event.person_id)
        self.assertFalse(Person.objects.filter(pk=person.pk).exists())

    def test_person_pages_require_staff(self) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        self.client.force_login(self.other)
        for path in ("/console/persons/", f"/console/persons/{person.pk}/edit/",
                     f"/console/persons/{person.pk}/delete/"):
            for method in (self.client.get, self.client.post):
                with self.subTest(path=path, method=method.__name__):
                    self.assertEqual(method(path).status_code, 302)
        self.assertTrue(Person.objects.filter(pk=person.pk).exists())

    def test_edit_photo_body_limit(self) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        response = self.client.generic(
            "POST", f"/console/persons/{person.pk}/edit/", b"x" * 5_100_001,
            content_type="multipart/form-data; boundary=example",
        )
        self.assertEqual(response.status_code, 413)

    def test_staff_required_for_get_and_post(self) -> None:
        self.client.force_login(self.other)
        for response in (
            self.client.get("/console/persons/new/"),
            self._post(),
        ):
            self.assertEqual(response.status_code, 302)
            self.assertIn("/admin/login/", response["Location"])
        self.assertFalse(Person.objects.exists())

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_one_face_is_encrypted_and_photo_never_saved(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        detector_class.create.return_value.detect.return_value = (
            1, np.zeros((1, 15), dtype=np.float32)
        )
        recognizer = recognizer_class.create.return_value
        recognizer.feature.return_value = np.arange(128, dtype=np.float32).reshape(1, 128)
        with patch(
            "django.core.files.uploadhandler.TemporaryUploadedFile",
            side_effect=AssertionError("Se intentó crear un archivo temporal"),
        ):
            response = self._post()
        self.assertRedirects(response, "/console/persons/")
        person = Person.objects.get()
        self.assertEqual(person.name, "Persona de prueba")
        self.assertEqual(json.loads(person.face_embedding), list(range(128)))
        self.assertEqual(person.id.version, 4)
        recognizer.alignCrop.assert_called_once()
        recognizer.feature.assert_called_once()
        detector_class.create.return_value.detect.assert_called_once()
        detector_class.create.return_value.setInputSize.assert_not_called()
        with connection.cursor() as cursor:
            pk = Person._meta.pk.get_db_prep_value(person.pk, connection)
            cursor.execute("SELECT face_embedding FROM users_person WHERE id = %s", [pk])
            encrypted = bytes(cursor.fetchone()[0])
        self.assertNotEqual(encrypted, person.face_embedding.encode())
        self.assertNotIn(person.face_embedding.encode(), encrypted)
        self.assertEqual(
            {field.name for field in Person._meta.fields},
            {"id", "name", "face_embedding"},
        )

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_rejects_zero_or_multiple_faces(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        for faces in (None, np.zeros((2, 15), dtype=np.float32)):
            with self.subTest(faces=faces is None):
                detector = detector_class.create.return_value
                detector.reset_mock()
                detector.detect.return_value = (1, faces)
                response = self._post()
                self.assertContains(response, "exactamente un rostro")
                detector.detect.assert_called_once()
                detector.setInputSize.assert_not_called()
                self.assertFalse(Person.objects.exists())
        recognizer_class.create.assert_not_called()

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_retries_no_face_at_640_and_aligns_the_resized_image(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        detector = detector_class.create.return_value
        face = np.arange(15, dtype=np.float32).reshape(1, 15)
        detector.detect.side_effect = [(0, None), (1, face)]
        recognizer = recognizer_class.create.return_value
        recognizer.feature.return_value = np.ones((1, 128), dtype=np.float32)
        ok, photo = cv2.imencode(".png", np.zeros((1200, 800, 3), dtype=np.uint8))
        self.assertTrue(ok)

        response = self._post(photo.tobytes())

        self.assertRedirects(response, "/console/persons/")
        detector_class.create.assert_called_once_with(
            str(settings.NEXO_FACE_DETECTOR_PATH), "", (800, 1200), 0.9, 0.3, 5000
        )
        detector.setInputSize.assert_called_once_with((427, 640))
        self.assertEqual(detector.detect.call_count, 2)
        first_image = detector.detect.call_args_list[0].args[0]
        retry_image = detector.detect.call_args_list[1].args[0]
        self.assertEqual(first_image.shape, (1200, 800, 3))
        self.assertEqual(retry_image.shape, (640, 427, 3))
        aligned_image, aligned_face = recognizer.alignCrop.call_args.args
        self.assertIs(aligned_image, retry_image)
        np.testing.assert_array_equal(aligned_face, face[0])
        self.assertEqual(Person.objects.count(), 1)

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_retry_rejects_zero_or_multiple_faces(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        ok, photo = cv2.imencode(".png", np.zeros((800, 1200, 3), dtype=np.uint8))
        self.assertTrue(ok)
        for retry_faces in (None, np.empty((0, 15)), np.zeros((2, 15))):
            with self.subTest(count=None if retry_faces is None else len(retry_faces)):
                detector = detector_class.create.return_value
                detector.reset_mock()
                detector.detect.side_effect = [(0, np.empty((0, 15))), (0, retry_faces)]
                response = self._post(photo.tobytes())
                self.assertContains(response, "exactamente un rostro")
                self.assertEqual(detector.detect.call_count, 2)
                detector.setInputSize.assert_called_once_with((640, 427))
                self.assertFalse(Person.objects.exists())
        recognizer_class.create.assert_not_called()

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_multiple_original_faces_do_not_trigger_retry(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        detector = detector_class.create.return_value
        detector.detect.return_value = (1, np.zeros((2, 15), dtype=np.float32))
        ok, photo = cv2.imencode(".png", np.zeros((800, 1200, 3), dtype=np.uint8))
        self.assertTrue(ok)

        response = self._post(photo.tobytes())

        self.assertContains(response, "exactamente un rostro")
        detector.detect.assert_called_once()
        detector.setInputSize.assert_not_called()
        recognizer_class.create.assert_not_called()
        self.assertFalse(Person.objects.exists())

    def test_rejects_oversized_and_invalid_images(self) -> None:
        for photo in (b"x" * 5_000_001, b"not an image"):
            with self.subTest(size=len(photo)):
                response = self._post(photo)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(Person.objects.exists())

    @override_settings(NEXO_FACE_PHOTO_MAX_PIXELS=20_000_000, NEXO_FACE_PHOTO_MAX_SIDE=10_000)
    def test_png_dimensions_are_checked_before_opencv_decode(self) -> None:
        for width, height in ((10_001, 1), (1, 10_001), (5_000, 4_001)):
            with self.subTest(width=width, height=height):
                header = struct.pack(">II", width, height) + self.image[24:29]
                crc = struct.pack(">I", zlib.crc32(b"IHDR" + header))
                photo = self.image[:16] + header + crc + self.image[33:]
                with patch("users.views.cv2.imdecode") as decoder:
                    response = self._post(photo)
                self.assertContains(response, "dimensiones permitidas")
                decoder.assert_not_called()
                self.assertFalse(Person.objects.exists())

    @override_settings(NEXO_FACE_PHOTO_MAX_PIXELS=4_095, NEXO_FACE_PHOTO_MAX_SIDE=64)
    def test_jpeg_pixel_limit_is_configurable_and_checked_before_decode(self) -> None:
        canvas = np.zeros((64, 64, 3), dtype=np.uint8)
        cv2.putText(canvas, "X", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 1)
        ok, image = cv2.imencode(".jpg", canvas)
        self.assertTrue(ok)
        with patch("users.views.cv2.imdecode") as decoder:
            response = self._post(image.tobytes())
        self.assertContains(response, "dimensiones permitidas")
        decoder.assert_not_called()
        self.assertFalse(Person.objects.exists())

    @override_settings(NEXO_FACE_PHOTO_MAX_PIXELS=4_096, NEXO_FACE_PHOTO_MAX_SIDE=64)
    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_photo_at_configured_dimension_limits_is_accepted(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        detector_class.create.return_value.detect.return_value = (
            1, np.zeros((1, 15), dtype=np.float32)
        )
        recognizer_class.create.return_value.feature.return_value = np.zeros(
            (1, 128), dtype=np.float32
        )
        with patch("users.views.cv2.imdecode", wraps=cv2.imdecode) as decoder:
            response = self._post()
        self.assertRedirects(response, "/console/persons/")
        decoder.assert_called_once()
        self.assertEqual(Person.objects.count(), 1)

    def test_corrupt_image_is_rejected_before_opencv_decode(self) -> None:
        with patch("users.views.cv2.imdecode") as decoder:
            response = self._post(b"\xff\xd8\xff" + b"invalid")
        self.assertContains(response, "imagen válida")
        decoder.assert_not_called()
        self.assertFalse(Person.objects.exists())

    def test_asgi_registration_body_uses_memory(self) -> None:
        from config.asgi import _ASGIHandler, _face_request

        async def read_body() -> bytes:
            messages = iter([
                {"type": "http.request", "body": b"first", "more_body": True},
                {"type": "http.request", "body": b"second", "more_body": False},
            ])

            async def receive() -> dict[str, object]:
                return next(messages)

            token = _face_request.set(True)
            try:
                body = await _ASGIHandler().read_body(receive)
                self.assertFalse(hasattr(body, "name"))
                return body.read()
            finally:
                _face_request.reset(token)

        self.assertEqual(async_to_sync(read_body)(), b"firstsecond")

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_photo_at_exact_limit_is_accepted_in_memory(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        detector_class.create.return_value.detect.return_value = (
            1, np.zeros((1, 15), dtype=np.float32)
        )
        recognizer_class.create.return_value.feature.return_value = np.zeros(
            (1, 128), dtype=np.float32
        )
        image = self.image + b"\x00" * (5_000_000 - len(self.image))
        with patch(
            "django.core.files.uploadhandler.TemporaryUploadedFile",
            side_effect=AssertionError("Se intentó crear un archivo temporal"),
        ):
            response = self._post(image)
        self.assertRedirects(response, "/console/persons/")
        self.assertEqual(Person.objects.count(), 1)

    def test_wsgi_body_limit_is_checked_before_reading(self) -> None:
        from users.views import _FaceUploadMiddleware

        get_response = MagicMock(return_value=HttpResponse())
        middleware = _FaceUploadMiddleware(get_response)
        factory = RequestFactory()
        for size in (5_100_000, 5_100_001):
            with self.subTest(size=size):
                request = factory.generic(
                    "POST", "/console/persons/new/", b"",
                    content_type="multipart/form-data; boundary=example",
                    CONTENT_LENGTH=str(size),
                )
                with patch.object(request, "read", side_effect=AssertionError("Lectura inesperada")):
                    response = middleware(request)
                self.assertEqual(response.status_code, 200 if size == 5_100_000 else 413)
        self.assertEqual(get_response.call_count, 1)

    def test_wsgi_rejects_oversized_multipart_without_temporary_files(self) -> None:
        with patch(
            "django.core.files.uploadhandler.TemporaryUploadedFile",
            side_effect=AssertionError("Se intentó crear un archivo temporal"),
        ):
            response = self.client.generic(
                "POST",
                "/console/persons/new/",
                b"x" * 5_100_001,
                content_type="multipart/form-data; boundary=example",
            )
        self.assertEqual(response.status_code, 413)
        self.assertFalse(Person.objects.exists())

    def test_photo_over_limit_is_rejected_without_temporary_files(self) -> None:
        with patch(
            "django.core.files.uploadhandler.TemporaryUploadedFile",
            side_effect=AssertionError("Se intentó crear un archivo temporal"),
        ):
            response = self._post(b"x" * 5_000_001)
        self.assertContains(response, "5.000.000")
        self.assertFalse(Person.objects.exists())

    def test_asgi_stream_limit_across_chunks_without_temporary_files(self) -> None:
        from config.asgi import _ASGIHandler, _FaceBodyTooLarge, _face_request

        async def read_chunks(chunks: list[bytes]) -> bytes:
            parts = iter(chunks)
            remaining = len(chunks)

            async def receive() -> dict[str, object]:
                nonlocal remaining
                remaining -= 1
                return {
                    "type": "http.request",
                    "body": next(parts),
                    "more_body": remaining > 0,
                }

            token = _face_request.set(True)
            try:
                body = await _ASGIHandler().read_body(receive)
                try:
                    self.assertFalse(hasattr(body, "name"))
                    return body.read()
                finally:
                    body.close()
            finally:
                _face_request.reset(token)

        with patch(
            "tempfile.SpooledTemporaryFile",
            side_effect=AssertionError("Se intentó crear un archivo temporal"),
        ):
            data = async_to_sync(read_chunks)([b"a" * 2_500_000, b"b" * 2_600_000])
            self.assertEqual(len(data), 5_100_000)
            with self.assertRaises(_FaceBodyTooLarge):
                async_to_sync(read_chunks)([b"a" * 2_500_000, b"b" * 2_600_001])

    def test_asgi_temporary_file_guard_detects_default_handler(self) -> None:
        from config.asgi import _ASGIHandler, _face_request

        async def read_body() -> None:
            async def receive() -> dict[str, object]:
                return {"type": "http.request", "body": b"", "more_body": False}

            token = _face_request.set(False)
            try:
                await _ASGIHandler().read_body(receive)
            finally:
                _face_request.reset(token)

        with patch(
            "tempfile.SpooledTemporaryFile",
            side_effect=AssertionError("Se intentó crear un archivo temporal"),
        ):
            with self.assertRaisesRegex(AssertionError, "archivo temporal"):
                async_to_sync(read_body)()

    def test_asgi_rejects_oversized_stream_with_413(self) -> None:
        from config.asgi import application

        async def request() -> list[dict[str, object]]:
            chunks = iter([
                {"type": "http.request", "body": b"x" * 5_100_000, "more_body": True},
                {"type": "http.request", "body": b"x", "more_body": True},
            ])
            sent: list[dict[str, object]] = []

            async def receive() -> dict[str, object]:
                return next(chunks)

            async def send(message: dict[str, object]) -> None:
                sent.append(message)

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/console/persons/new/",
                "root_path": "",
                "query_string": b"",
                "headers": [],
                "server": ("localhost", 80),
                "client": ("127.0.0.1", 1234),
            }
            await application(scope, receive, send)
            return sent

        with patch(
            "tempfile.SpooledTemporaryFile",
            side_effect=AssertionError("Se intentó crear un archivo temporal"),
        ):
            sent = async_to_sync(request)()
        self.assertEqual(sent[0]["status"], 413)
        self.assertEqual(sent[-1]["type"], "http.response.body")


@override_settings(
    SECURE_SSL_REDIRECT=False,
    FILE_UPLOAD_MAX_MEMORY_SIZE=0,
    ALLOWED_HOSTS=["testserver"],
)
class PersonRegistrationAsgiTests(TransactionTestCase):
    def setUp(self) -> None:
        staff = User.objects.create_user(
            username="asgi-operator", password="test-password", is_staff=True
        )
        self.client.force_login(staff)
        canvas = np.zeros((64, 64, 3), dtype=np.uint8)
        cv2.putText(canvas, "X", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 1)
        ok, image = cv2.imencode(".png", canvas)
        self.assertTrue(ok)
        self.image = image.tobytes()

    def _multipart(self) -> bytes:
        return encode_multipart(
            "face-boundary",
            {
                "name": "Persona ASGI",
                "photo": SimpleUploadedFile("face.png", self.image, "image/png"),
            },
        )

    def _request(
        self, path: str, chunks: list[bytes],
    ) -> list[dict[str, object]]:
        from config.asgi import application

        csrf = "a" * 32
        session = self.client.cookies["sessionid"].value
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "root_path": "",
            "query_string": b"",
            "headers": [
                (b"host", b"testserver"),
                (b"content-type", b"multipart/form-data; boundary=face-boundary"),
                (b"cookie", f"sessionid={session}; csrftoken={csrf}".encode("ascii")),
                (b"x-csrftoken", csrf.encode("ascii")),
            ],
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
        }

        async def run() -> list[dict[str, object]]:
            parts = iter(chunks)
            remaining = len(chunks)
            sent: list[dict[str, object]] = []

            async def receive() -> dict[str, object]:
                nonlocal remaining
                if remaining:
                    remaining -= 1
                    return {
                        "type": "http.request",
                        "body": next(parts),
                        "more_body": remaining > 0,
                    }
                await asyncio.Event().wait()
                return {"type": "http.disconnect"}

            async def send(message: dict[str, object]) -> None:
                sent.append(message)

            await application(scope, receive, send)
            return sent

        with (
            patch(
                "tempfile.SpooledTemporaryFile",
                side_effect=AssertionError("Se intentó crear un archivo temporal ASGI"),
            ),
            patch(
                "django.core.files.uploadhandler.TemporaryUploadedFile",
                side_effect=AssertionError("Se intentó crear un archivo temporal de carga"),
            ),
        ):
            return async_to_sync(run)()

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_multipart_without_content_length_is_registered(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        detector_class.create.return_value.detect.return_value = (
            1, np.zeros((1, 15), dtype=np.float32)
        )
        recognizer_class.create.return_value.feature.return_value = np.zeros(
            (1, 128), dtype=np.float32
        )
        body = self._multipart()
        sent = self._request("/console/persons/new/", [body[:31], body[31:]])
        self.assertEqual(sent[0]["status"], 302)
        self.assertEqual(Person.objects.get().name, "Persona ASGI")

    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_edit_multipart_without_content_length_uses_memory(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        detector_class.create.return_value.detect.return_value = (
            1, np.zeros((1, 15), dtype=np.float32)
        )
        recognizer_class.create.return_value.feature.return_value = np.full(
            (1, 128), 2, dtype=np.float32
        )
        body = self._multipart()
        sent = self._request(f"/console/persons/{person.pk}/edit/", [body[:31], body[31:]])
        self.assertEqual(sent[0]["status"], 302)
        person.refresh_from_db()
        self.assertEqual(person.name, "Persona ASGI")
        self.assertEqual(json.loads(person.face_embedding), [2.0] * 128)

    def test_edit_rejects_oversized_asgi_stream(self) -> None:
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        sent = self._request(
            f"/console/persons/{person.pk}/edit/", [b"x" * 5_100_000, b"x"]
        )
        self.assertEqual(sent[0]["status"], 413)

    @override_settings(FORCE_SCRIPT_NAME="/nexo")
    @patch("users.views.cv2.FaceRecognizerSF")
    @patch("users.views.cv2.FaceDetectorYN")
    def test_forced_script_name_uses_memory_and_registers(
        self, detector_class: MagicMock, recognizer_class: MagicMock
    ) -> None:
        detector_class.create.return_value.detect.return_value = (
            1, np.zeros((1, 15), dtype=np.float32)
        )
        recognizer_class.create.return_value.feature.return_value = np.zeros(
            (1, 128), dtype=np.float32
        )
        body = self._multipart()
        sent = self._request("/nexo/console/persons/new/", [body[:31], body[31:]])
        self.assertEqual(sent[0]["status"], 302)
        self.assertEqual(Person.objects.get().name, "Persona ASGI")

    @override_settings(FORCE_SCRIPT_NAME="/nexo")
    def test_forced_script_name_rejects_oversized_stream(self) -> None:
        sent = self._request(
            "/nexo/console/persons/new/", [b"x" * 5_100_000, b"x"]
        )
        self.assertEqual(sent[0]["status"], 413)
        self.assertFalse(Person.objects.exists())

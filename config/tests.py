from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta, timezone as datetime_timezone
import json
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from decimal import Decimal

from actuators.models import Actuator, TasmotaAction
from audit.models import OutboxItem
from config.forms import ActivationRuleForm
from config.models import SystemParameters
from ingestion.models import Camera, DetectionEvent, PersonDetectionEvent
from plates.models import ListVehicles, Vehicle
from rules.models import ActivationRule
from users.models import Person


@override_settings(NEXO_FACE_MATCH_MIN_SIMILARITY=0.73)
class SystemParametersTests(TestCase):
    url = "/console/parameters/"

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="operator", password="test-password", is_staff=True,
        )
        self.client.force_login(self.user)

    def test_initial_defaults_follow_environment_without_creating_record(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Parametrización")
        self.assertEqual(
            response.context["form"].initial["face_match_min_similarity"], Decimal("0.73")
        )
        self.assertEqual(response.context["form"].initial["recent_events_page_size"], 8)
        self.assertFalse(SystemParameters.objects.exists())
        self.assertContains(self.client.get("/"), 'href="/console/parameters/"')

    def test_save_update_and_invalid_values(self):
        response = self.client.post(self.url, {
            "face_match_min_similarity": "0.8500", "recent_events_page_size": "5",
        })
        self.assertRedirects(response, self.url)
        parameters = SystemParameters.objects.get()
        self.assertEqual(parameters.face_match_min_similarity, Decimal("0.8500"))
        self.assertEqual(parameters.recent_events_page_size, 5)
        for similarity, page_size in (("-0.1", "5"), ("1.01", "5"), ("0.8", "0"), ("0.8", "101")):
            response = self.client.post(self.url, {
                "face_match_min_similarity": similarity, "recent_events_page_size": page_size,
            })
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["form"].errors)
            parameters.refresh_from_db()
            self.assertEqual(parameters.face_match_min_similarity, Decimal("0.8500"))
            self.assertEqual(parameters.recent_events_page_size, 5)
        self.assertRedirects(self.client.post(self.url, {
            "face_match_min_similarity": "0.6500", "recent_events_page_size": "3",
        }), self.url)
        self.assertEqual(SystemParameters.objects.count(), 1)
        parameters.refresh_from_db()
        self.assertEqual(parameters.face_match_min_similarity, Decimal("0.6500"))
        self.assertEqual(parameters.recent_events_page_size, 3)

    def test_requires_staff(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.user.is_staff = False
        self.user.save(update_fields=["is_staff"])
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(self.url, {
            "face_match_min_similarity": "0.2", "recent_events_page_size": "5",
        }).status_code, 302)
        self.assertFalse(SystemParameters.objects.exists())

    def test_page_size_applies_to_dashboard_and_refresh(self):
        self.client.post(self.url, {
            "face_match_min_similarity": "0.8", "recent_events_page_size": "2",
        })
        for index in range(3):
            PersonDetectionEvent.objects.create(
                event_id=uuid.uuid4(), camera_id="camera-01", timestamp=timezone.now(),
            )
        for path in ("/", "/console/recent-events/"):
            self.assertEqual(len(self.client.get(path).context["recent_events"]), 2)
            self.assertEqual(len(self.client.get(path, {"page": 2}).context["recent_events"]), 1)


class CameraCrudTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="operator",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(user)

    def test_create_edit_and_delete_camera(self):
        response = self.client.post("/console/cameras/new/", {"name": "camera-01"})
        self.assertRedirects(response, "/console/cameras/")
        camera = Camera.objects.get(name="camera-01")

        self.client.post(f"/console/cameras/{camera.id}/edit/", {"name": "entrada"})
        camera.refresh_from_db()
        self.assertEqual(camera.name, "entrada")

        self.client.post(f"/console/cameras/{camera.id}/delete/")
        self.assertFalse(Camera.objects.exists())

    def test_rejects_duplicate_camera_name(self):
        Camera.objects.create(name="camera-01")

        response = self.client.post("/console/cameras/new/", {"name": "camera-01"})

        self.assertContains(response, "Ya existe una cámara con ese nombre.")
        self.assertEqual(Camera.objects.count(), 1)

    def test_camera_with_rules_cannot_be_deleted(self):
        camera = Camera.objects.create(name="camera-01")
        actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        action = TasmotaAction.objects.create(
            actuator=actuator, name="Abrir", command="Power ON"
        )
        vehicle_list = ListVehicles.objects.create(name="Lista")
        ActivationRule.objects.create(
            vehicle_list=vehicle_list,
            actuator=actuator,
            action=action,
            camera=camera,
        )

        self.client.post(f"/console/cameras/{camera.id}/delete/")

        self.assertTrue(Camera.objects.filter(pk=camera.pk).exists())

    def test_rule_form_offers_camera_selector(self):
        Camera.objects.create(name="camera-01")

        response = self.client.get("/console/rules/new/")

        self.assertContains(response, "Cámara:")
        self.assertContains(response, "camera-01")


class ListFormVehiclesTableTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="operator",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(user)

    def test_edit_page_shows_related_vehicles_below_the_field(self):
        vehicle = Vehicle.objects.create(plate="AB123CD", make="Ford", color="Rojo")
        other = Vehicle.objects.create(plate="ZZ999ZZ")
        vehicle_list = ListVehicles.objects.create(name="Barrio")
        vehicle_list.vehicles.add(vehicle)

        response = self.client.get(f"/console/lists/{vehicle_list.id}/edit/")

        content = response.content.decode()
        self.assertLess(content.index("Vehículos:"), content.index("list-vehicles-table"))
        self.assertContains(response, f'<tr data-vehicle-id="{vehicle.id}">')
        self.assertContains(response, f'<tr data-vehicle-id="{other.id}" hidden>')
        self.assertContains(response, "Ford")
        self.assertContains(response, '<tr id="list-vehicles-empty" hidden>')
        self.assertContains(response, ">Agregar</button>")
        self.assertNotContains(response, 'type="checkbox"')
        self.assertContains(response, f'<option value="{vehicle.id}" selected>')

    def test_new_list_page_shows_empty_selection(self):
        Vehicle.objects.create(plate="AB123CD")

        response = self.client.get("/console/lists/new/")

        self.assertContains(response, '<tr id="list-vehicles-empty">')
        self.assertContains(response, "No hay vehículos en la lista.")

    def test_table_keeps_vehicles_selected_in_invalid_submission(self):
        vehicle = Vehicle.objects.create(plate="AB123CD")

        response = self.client.post(
            "/console/lists/new/",
            {"name": "", "vehicles": [str(vehicle.id)]},
        )

        self.assertContains(response, f'<tr data-vehicle-id="{vehicle.id}">')


    def test_lists_page_shows_active_vehicle_count(self):
        active = Vehicle.objects.create(plate="AB123CD")
        inactive = Vehicle.objects.create(plate="ZZ999ZZ", active=False)
        vehicle_list = ListVehicles.objects.create(name="Barrio")
        vehicle_list.vehicles.add(active, inactive)

        response = self.client.get("/console/lists/")

        self.assertContains(response, "<td>1</td>")
        self.assertNotContains(response, "AB123CD")


class RecentEventsTableTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="operator",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(user)
        self.camera = Camera.objects.create(name="camera-01")
        self.actuator = Actuator.objects.create(name="Porton", ip="192.168.1.43")
        self.action = TasmotaAction.objects.create(
            actuator=self.actuator, name="Abrir", command="Power ON"
        )
        self.vehicle = Vehicle.objects.create(
            plate="AB123CD", make="Ford", model="Ka", color="Rojo"
        )
        self.vehicle_list = ListVehicles.objects.create(name="Barrio")
        self.vehicle_list.vehicles.add(self.vehicle)

    def create_event(self, plate="AB123CD", camera_id="camera-01"):
        return DetectionEvent.objects.create(
            schema_version=1,
            camera_id=camera_id,
            read_id=f"read-{plate}-{camera_id}",
            timestamp=timezone.now(),
            data=plate or None,
            valid=True,
            confidence="0.9876",
        )

    def create_rule(self, **kwargs):
        defaults = {
            "vehicle_list": self.vehicle_list,
            "actuator": self.actuator,
            "action": self.action,
            "camera": self.camera,
        }
        defaults.update(kwargs)
        return ActivationRule.objects.create(**defaults)

    def test_table_shows_list_and_plate_popup_instead_of_vehicle_columns(self):
        self.create_event()

        response = self.client.get("/console/recent-events/")

        self.assertContains(response, "<th>Lista</th>")
        self.assertContains(response, "<th>Acción</th>")
        self.assertNotContains(response, "<th>Marca</th>")
        self.assertContains(response, "<td>Barrio</td>")
        self.assertContains(response, "<strong>Marca:</strong> Ford")
        self.assertContains(response, "<strong>Modelo:</strong> Ka")
        self.assertContains(response, "<strong>Color:</strong> Rojo")

    def test_recent_events_include_known_and_unknown_persons_in_detection_order(self):
        plate = self.create_event()
        now = timezone.now()
        plate.timestamp = now - timedelta(seconds=2)
        plate.save(update_fields=["timestamp"])
        person = Person.objects.create(name="Ana", face_embedding=json.dumps([1.0] * 128))
        known = PersonDetectionEvent.objects.create(
            event_id=uuid.uuid4(), camera_id="camera-known", timestamp=now,
            person=person, similarity="0.9500",
        )
        unknown = PersonDetectionEvent.objects.create(
            event_id=uuid.uuid4(), camera_id="camera-unknown",
            timestamp=now - timedelta(seconds=1), similarity="0.4000",
        )

        for path in ("/", "/console/recent-events/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertContains(response, "<th>Tipo</th>")
                self.assertContains(response, "<th>Identificación</th>")
                content = response.content.decode()
                self.assertLess(content.index("camera-known"), content.index("camera-unknown"))
                self.assertLess(content.index("camera-unknown"), content.index("AB123CD"))
                self.assertContains(response, "Ana")
                self.assertContains(response, "Desconocido")
                self.assertContains(response, f"/console/recent-person-events/{known.pk}/images/person/")
                self.assertNotContains(response, f"/console/recent-person-events/{known.pk}/images/face/")
                self.assertContains(response, f"/console/recent-person-events/{unknown.pk}/images/person/")
                self.assertNotContains(response, "0.9500")

    def test_recent_events_limit_applies_across_both_types(self):
        now = timezone.now()
        for index in range(9):
            PersonDetectionEvent.objects.create(
                event_id=uuid.uuid4(), camera_id=f"person-{index}",
                timestamp=now - timedelta(seconds=index),
            )
        plate = self.create_event()
        plate.timestamp = now - timedelta(seconds=4, microseconds=1)
        plate.save(update_fields=["timestamp"])
        response = self.client.get("/console/recent-events/")
        self.assertContains(response, "AB123CD")
        self.assertContains(response, "person-6")
        self.assertNotContains(response, "person-7")
        self.assertNotContains(response, "person-8")

    def test_pagination_covers_both_types_and_stable_timestamp_ties(self):
        now = timezone.now()
        for index in range(10):
            event = self.create_event(plate=f"P{index:04}")
            event.timestamp = now
            event.save(update_fields=["timestamp"])
            PersonDetectionEvent.objects.create(
                event_id=uuid.uuid4(), camera_id="camera-01", timestamp=now,
            )

        pages = []
        for page_number in (1, 2, 3):
            response = self.client.get("/console/recent-events/", {"page": page_number})
            events = response.context["recent_events"]
            pages.append([(event.get("is_person", False), str(event["id"])) for event in events])
            self.assertEqual(response.context["recent_events_page"].number, page_number)
        self.assertEqual([len(page) for page in pages], [8, 8, 4])
        self.assertEqual(len(set(sum(pages, []))), 20)
        self.assertTrue(any(kind for kind, _ in sum(pages, [])))
        self.assertTrue(any(not kind for kind, _ in sum(pages, [])))

    def test_filters_apply_to_both_types_before_pagination(self):
        timestamp = datetime(2026, 12, 2, 1, 30, tzinfo=datetime_timezone.utc)
        matching_plate = self.create_event()
        matching_plate.timestamp = timestamp
        matching_plate.save(update_fields=["timestamp"])
        PersonDetectionEvent.objects.create(
            event_id=uuid.uuid4(), camera_id="camera-01", timestamp=timestamp,
        )
        PersonDetectionEvent.objects.create(
            event_id=uuid.uuid4(), camera_id="camera-02", timestamp=timestamp,
        )
        other_date = self.create_event(plate="XY987ZT")
        other_date.timestamp = timestamp + timedelta(days=1)
        other_date.save(update_fields=["timestamp"])

        with timezone.override("America/Argentina/Buenos_Aires"):
            filters = {"date": "2026-12-01", "camera": "camera-01"}
            for path in ("/", "/console/recent-events/"):
                response = self.client.get(path, filters)
                self.assertEqual(len(response.context["recent_events"]), 2)
                self.assertEqual(
                    {event["type"] for event in response.context["recent_events"]},
                    {"Vehículo", "Persona"},
                )
                for event_type, expected in (("plate", "Vehículo"), ("person", "Persona")):
                    response = self.client.get(path, {**filters, "type": event_type})
                    self.assertEqual(
                        [event["type"] for event in response.context["recent_events"]], [expected]
                    )

    def test_pagination_links_keep_filters_and_invalid_filters_show_errors(self):
        for index in range(9):
            self.create_event(plate=f"P{index:04}")
        response = self.client.get(
            "/console/recent-events/", {"camera": "camera-01", "type": "plate"},
        )
        self.assertContains(response, "camera=camera-01&amp;type=plate&amp;page=2")
        response = self.client.get("/", {"camera": "camera-01", "type": "plate", "page": 2})
        self.assertEqual(len(response.context["recent_events"]), 1)
        self.assertContains(response, "camera=camera-01&amp;type=plate&amp;page=1")

        response = self.client.get("/console/recent-events/", {"date": "invalid"})
        self.assertContains(response, "Ingresa una fecha válida.")
        self.assertEqual(response.context["recent_events"], [])
        response = self.client.get("/console/recent-events/", {"type": "invalid"})
        self.assertContains(response, "Selecciona un tipo válido.")
        self.assertEqual(response.context["recent_events"], [])

    def test_person_images_are_served_safely_from_configured_root(self):
        event = PersonDetectionEvent.objects.create(
            event_id=uuid.uuid4(), camera_id="camera-01", timestamp=timezone.now(),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            image_dir = root / "2026" / "12" / "11" / "camera-01"
            image_dir.mkdir(parents=True)
            for kind in ("face", "person"):
                image = image_dir / f"{event.event_id}_{kind}.jpg"
                image.write_bytes(f"{kind} image".encode())
                setattr(event, f"{kind}_image_uri", str(image.relative_to(root)))
            event.save()
            with override_settings(DETECTION_IMAGES_ROOT=root):
                url = f"/console/recent-person-events/{event.pk}/images/person/"
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(b"".join(response.streaming_content), b"person image")
                self.assertEqual(response["Content-Type"], "image/jpeg")
                self.assertEqual(
                    self.client.get(f"/console/recent-person-events/{event.pk}/images/face/").status_code,
                    404,
                )
                event.person_image_uri = f"../{event.event_id}_person.jpg"
                event.save()
                self.assertEqual(self.client.get(url).status_code, 404)
                event.person_image_uri = str(image_dir / f"{event.event_id}_face.jpg")
                event.save()
                self.assertEqual(self.client.get(url).status_code, 404)
                event.person_image_uri = None
                event.save()
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(
                    self.client.get(f"/console/recent-person-events/{event.pk}/images/plate/").status_code,
                    404,
                )
                self.client.logout()
                self.assertEqual(self.client.get(url).status_code, 302)

    def test_event_images_are_served_from_configured_root(self):
        event = self.create_event()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            image_dir = root / "2026" / "12" / "11" / "camera-01"
            image_dir.mkdir(parents=True)
            image = image_dir / f"{event.read_id}_vehicle.jpg"
            image.write_bytes(b"vehicle image")
            event.vehicle_image_uri = rf"data\images\2026\12\11\camera-01\{image.name}"
            event.save()
            with override_settings(DETECTION_IMAGES_ROOT=root):
                table = self.client.get("/console/recent-events/")
                self.assertContains(table, f"/console/recent-events/{event.id}/images/vehicle/")
                self.assertNotContains(table, f"/console/recent-events/{event.id}/images/plate/")
                response = self.client.get(f"/console/recent-events/{event.id}/images/vehicle/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(b"".join(response.streaming_content), b"vehicle image")
                self.assertEqual(response["Content-Type"], "image/jpeg")
                download = self.client.get(f"/console/recent-events/{event.id}/images/vehicle/?download=1")
                self.assertEqual(b"".join(download.streaming_content), image.read_bytes())
                self.assertEqual(download["Content-Disposition"], f'attachment; filename="{image.name}"')
                self.assertEqual(self.client.get(f"/console/recent-events/{event.id}/images/plate/").status_code, 404)

    def test_person_image_and_unknown_identification(self):
        event = self.create_event(plate="")
        event.type = "person"
        event.data = [0.123456] * 128
        event.image = b"\xff\xd8\xffimage\xff\xd9"
        event.save()
        table = self.client.get("/console/recent-events/")
        self.assertContains(table, "Desconocido")
        self.assertNotContains(table, "0.123456")
        self.assertContains(table, "Ver imagen")
        self.assertNotContains(table, "Ver imágenes")
        response = self.client.get(f"/console/recent-events/{event.id}/images/vehicle/")
        self.assertEqual(response.content, bytes(event.image))
        self.assertEqual(response["Content-Type"], "image/jpeg")
        dashboard = self.client.get("/")
        self.assertContains(dashboard, "Imagen de la detección")
        self.assertNotContains(dashboard, "Imágenes de la detección")
        self.assertEqual(dashboard.content.decode().count('<img alt="Imagen de la detección">'), 1)
        rule = self.create_rule()
        self.assertNotContains(table, "action-run")
        response = self.client.post(f"/console/recent-events/{event.id}/rules/{rule.id}/execute/")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(OutboxItem.objects.exists())

    def test_vehicle_without_plate_is_unknown(self):
        self.create_event(plate="")
        self.assertContains(self.client.get("/console/recent-events/"), "Desconocido")

    def test_mobile_person_is_in_person_filter_not_vehicle_filter(self):
        event = self.create_event(plate="")
        event.type = "person"
        event.data = [0.2] * 128
        event.save()
        person_response = self.client.get("/console/recent-events/", {"type": "person"})
        self.assertEqual(len(person_response.context["recent_events"]), 1)
        self.assertEqual(person_response.context["recent_events"][0]["identification"], "Desconocido")
        vehicle_response = self.client.get("/console/recent-events/", {"type": "plate"})
        self.assertEqual(vehicle_response.context["recent_events"], [])

    def test_legacy_image_lookup_and_invalid_paths(self):
        event = self.create_event()
        with TemporaryDirectory() as directory:
            root = Path(directory) / "images"
            image_dir = root / "2026" / "12" / "11" / "camera-01"
            image_dir.mkdir(parents=True)
            image = image_dir / f"{event.read_id}_vehicle.jpg"
            image.write_bytes(b"vehicle image")
            url = f"/console/recent-events/{event.id}/images/vehicle/"
            with override_settings(DETECTION_IMAGES_ROOT=root):
                response = self.client.get(url)
                self.assertEqual(b"".join(response.streaming_content), b"vehicle image")
                event.vehicle_image_uri = f"../{image.name}"
                event.save()
                self.assertEqual(self.client.get(url).status_code, 404)
                event.vehicle_image_uri = str(image)
                event.save()
                response = self.client.get(url)
                self.assertEqual(b"".join(response.streaming_content), b"vehicle image")
                event.vehicle_image_uri = ""
                event.save()
                duplicate = root / "other" / image.name
                duplicate.parent.mkdir()
                duplicate.write_bytes(b"other image")
                self.assertEqual(self.client.get(url).status_code, 404)
                self.client.logout()
                self.assertEqual(self.client.get(url).status_code, 302)

    def test_unknown_plate_has_no_popup_or_list(self):
        self.create_event(plate="ZZ999ZZ")

        response = self.client.get("/console/recent-events/")

        self.assertNotContains(response, "plate-popup")
        self.assertContains(response, "<td>—</td>")

    def test_automatic_rule_action_is_shown_in_red_without_button(self):
        event = self.create_event()
        rule = self.create_rule()
        OutboxItem.objects.create(
            detection=event, rule=rule, actuator=self.actuator, action=self.action
        )

        response = self.client.get("/console/recent-events/")

        self.assertContains(response, 'class="action-done"')
        self.assertContains(response, "Porton - Abrir")
        self.assertNotContains(response, "action-run")

    def test_manual_pending_rule_action_is_executable_and_red_after_running(self):
        event = self.create_event()
        rule = self.create_rule(run_immediately=False)
        item = OutboxItem.objects.create(
            detection=event, rule=rule, actuator=self.actuator, action=self.action
        )

        response = self.client.get("/console/recent-events/")
        self.assertContains(response, 'class="action-run"')

        with patch("audit.worker.urllib.request.urlopen") as urlopen:
            response_mock = urlopen.return_value.__enter__.return_value
            response_mock.status = 200
            response_mock.headers = {}
            self.client.post(
                f"/console/recent-events/{event.id}/rules/{rule.id}/execute/"
            )
        item.refresh_from_db()
        self.assertEqual(item.status, OutboxItem.Status.SENT)

        response = self.client.get("/console/recent-events/")
        self.assertContains(response, 'class="action-done"')
        self.assertNotContains(response, "action-run")

    def test_camera_rule_is_offered_in_green_when_plate_has_no_list(self):
        event = self.create_event(plate="ZZ999ZZ")
        rule = self.create_rule()

        response = self.client.get("/console/recent-events/")

        self.assertContains(response, 'class="action-run"')
        self.assertContains(response, "Porton - Abrir")

        with patch("audit.worker.urllib.request.urlopen") as urlopen:
            response_mock = urlopen.return_value.__enter__.return_value
            response_mock.status = 200
            response_mock.headers = {}
            self.client.post(
                f"/console/recent-events/{event.id}/rules/{rule.id}/execute/"
            )
            repeated = self.client.post(
                f"/console/recent-events/{event.id}/rules/{rule.id}/execute/"
            )

        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(
            OutboxItem.objects.get(detection=event, rule=rule).status,
            OutboxItem.Status.SENT,
        )
        self.assertEqual(repeated.status_code, 302)

    def test_rule_from_other_camera_cannot_be_executed(self):
        event = self.create_event(plate="ZZ999ZZ", camera_id="camera-02")
        rule = self.create_rule()

        with patch("audit.worker.urllib.request.urlopen") as urlopen:
            self.client.post(
                f"/console/recent-events/{event.id}/rules/{rule.id}/execute/"
            )

        urlopen.assert_not_called()
        self.assertFalse(OutboxItem.objects.exists())

    def test_execute_requires_post(self):
        event = self.create_event()
        rule = self.create_rule()

        response = self.client.get(
            f"/console/recent-events/{event.id}/rules/{rule.id}/execute/"
        )

        self.assertEqual(response.status_code, 405)


class RecentEventsRefreshTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="operator",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(user)

    def test_dashboard_contains_recent_events_panel_and_refresh_script(self):
        response = self.client.get("/")

        self.assertContains(response, 'id="recent-events"')
        self.assertContains(response, 'data-refresh-url="/console/recent-events/"')
        self.assertContains(response, "setTimeout(refreshRecentEvents, interval)")
        self.assertContains(response, "refreshUrl.search = window.location.search")
        self.assertContains(response, "panel.contains(document.activeElement)")
        self.assertContains(response, "hasPendingFilters(panel)")

    def test_refresh_endpoint_returns_newly_processed_detection(self):
        DetectionEvent.objects.create(
            schema_version=1,
            camera_id="camera-live",
            read_id="read-live",
            timestamp=timezone.now(),
            data="AB123CD",
            valid=True,
            confidence="0.9876",
        )

        response = self.client.get("/console/recent-events/")

        self.assertContains(response, "AB123CD")
        self.assertContains(response, "camera-live")

    def test_refresh_endpoint_requires_staff_access(self):
        self.client.logout()

        response = self.client.get("/console/recent-events/")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_rule_action_selector_displays_action_name(self):
        actuator = Actuator.objects.create(
            name="Puerta",
            ip="192.168.1.20",
        )
        action = TasmotaAction.objects.create(
            actuator=actuator,
            name="Abrir puerta",
            command="Power On",
        )

        form = ActivationRuleForm()

        self.assertIn(action.name, str(form["action"]))

from unittest.mock import patch

from django.test import TestCase

from actuators.models import Actuator, TasmotaAction
from actuators.tasmota import build_tasmota_url, describe_tasmota_url
from audit.models import ActivationAudit, OutboxItem
from audit.worker import process_pending_items
from ingestion.models import DetectionEvent
from plates.models import ListVehicles, Vehicle
from rules.models import ActivationRule


class TasmotaUrlTests(TestCase):
    def test_encodes_command_and_credentials_once(self):
        actuator = Actuator(
            name="Porton",
            ip="192.168.1.43",
            user="ad&min",
            password="p%ss=word",
        )

        url = build_tasmota_url(actuator, "Power & Mode=ON")

        self.assertEqual(
            url,
            "http://192.168.1.43/cm?"
            "user=ad%26min&password=p%25ss%3Dword&cmnd=Power%20%26%20Mode%3DON",
        )

    def test_rejects_public_ip(self):
        actuator = Actuator(name="Public", ip="8.8.8.8")

        with self.assertRaises(ValueError):
            build_tasmota_url(actuator, "Power ON")

    def test_description_redacts_credentials_and_command(self):
        actuator = Actuator(
            name="Porton",
            ip="192.168.1.43",
            user="admin",
            password="secret",
        )

        description = describe_tasmota_url(actuator)

        self.assertIn("http://192.168.1.43/cm?", description)
        self.assertIn("user=[REDACTED]", description)
        self.assertIn("password=[REDACTED]", description)
        self.assertIn("cmnd=[REDACTED]", description)
        self.assertNotIn("admin", description)
        self.assertNotIn("secret", description)
        self.assertNotIn("Power", description)


class OutboxWorkerTests(TestCase):
    def setUp(self):
        vehicle = Vehicle.objects.create(plate="AB123CD")
        vehicle_list = ListVehicles.objects.create(name="Lista de pruebas")
        vehicle_list.vehicles.add(vehicle)
        actuator = Actuator.objects.create(
            name="Porton",
            ip="192.168.1.43",
            user="admin",
            password="secret",
        )
        action = TasmotaAction.objects.create(
            actuator=actuator,
            name="Encender",
            command="Power ON",
        )
        rule = ActivationRule.objects.create(
            vehicle_list=vehicle_list,
            actuator=actuator,
            action=action,
            min_confidence="0.8000",
        )
        event = DetectionEvent.objects.create(
            schema_version=1,
            camera_id="camera-01",
            read_id="read-worker-01",
            timestamp="2026-12-01T19:42:39.435-03:00",
            plate="AB123CD",
            valid=True,
            confidence="0.9000",
        )
        self.item = OutboxItem.objects.create(
            detection=event,
            rule=rule,
            actuator=actuator,
            action=action,
        )

    @patch("audit.worker.urllib.request.urlopen")
    def test_worker_sends_without_real_network_and_audits(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        response.status = 200
        response.headers = {"Content-Length": "14"}

        with self.assertLogs("audit.worker", level="DEBUG") as log_context:
            processed = process_pending_items()

        self.assertEqual(processed, 1)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OutboxItem.Status.SENT)
        self.assertEqual(ActivationAudit.objects.get(read_id="read-worker-01").result, "sent")
        log_output = "\n".join(log_context.output)
        self.assertIn("read-worker-01", log_output)
        self.assertIn("runImmediately=True", log_output)
        self.assertIn("actuator_id=", log_output)
        self.assertIn("action_id=", log_output)
        self.assertIn("http_status=200", log_output)
        self.assertIn("url_template=", log_output)
        self.assertNotIn("secret", log_output)
        self.assertNotIn("Power%20ON", log_output)

    @patch("audit.worker.urllib.request.urlopen", side_effect=TimeoutError())
    def test_worker_terminal_failure_is_audited(self, urlopen):
        processed = process_pending_items()

        self.assertEqual(processed, 1)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OutboxItem.Status.FAILED)
        self.assertEqual(self.item.result_code, "timeout")

    @patch("audit.worker.urllib.request.urlopen")
    def test_watch_mode_leaves_non_immediate_action_pending(self, urlopen):
        self.item.rule.run_immediately = False
        self.item.rule.save(update_fields=["run_immediately"])

        processed_immediate = process_pending_items(immediate_only=True)
        self.item.refresh_from_db()

        self.assertEqual(processed_immediate, 0)
        self.assertEqual(self.item.status, OutboxItem.Status.PENDING)
        urlopen.return_value.__enter__.return_value.status = 200

        processed_manual = process_pending_items()

        self.assertEqual(processed_manual, 1)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OutboxItem.Status.SENT)

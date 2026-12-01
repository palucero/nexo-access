from unittest.mock import patch

from django.test import TestCase

from actuators.models import Actuator, TasmotaAction
from actuators.tasmota import build_tasmota_url
from audit.models import ActivationAudit, OutboxItem
from audit.worker import process_pending_items
from ingestion.models import DetectionEvent
from plates.models import Plate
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


class OutboxWorkerTests(TestCase):
    def setUp(self):
        plate = Plate.objects.create(plate="AB123CD")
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
            plate=plate,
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

        processed = process_pending_items()

        self.assertEqual(processed, 1)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OutboxItem.Status.SENT)
        self.assertEqual(ActivationAudit.objects.get(read_id="read-worker-01").result, "sent")

    @patch("audit.worker.urllib.request.urlopen", side_effect=TimeoutError())
    def test_worker_terminal_failure_is_audited(self, urlopen):
        processed = process_pending_items()

        self.assertEqual(processed, 1)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OutboxItem.Status.FAILED)
        self.assertEqual(self.item.result_code, "timeout")

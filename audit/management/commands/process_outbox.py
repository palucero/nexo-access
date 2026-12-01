from django.core.management.base import BaseCommand

from audit.worker import process_pending_items


class Command(BaseCommand):
    help = "Process durable Tasmota outbox items once"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        processed = process_pending_items(options["limit"])
        self.stdout.write(self.style.SUCCESS(f"Processed {processed} outbox items"))

import time

from django.core.management.base import BaseCommand, CommandError

from audit.worker import process_pending_items


class Command(BaseCommand):
    help = "Process durable Tasmota outbox items"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument(
            "--watch",
            action="store_true",
            help="Continuously process actions with runImmediately=true",
        )
        parser.add_argument(
            "--poll-interval",
            type=float,
            default=0.25,
            help="Seconds to wait between checks in watch mode",
        )

    def handle(self, *args, **options):
        if options["watch"]:
            poll_interval = options["poll_interval"]
            if poll_interval <= 0:
                raise CommandError("--poll-interval must be greater than zero")
            self.stdout.write("Watching for runImmediately actions; press Ctrl+C to stop.")
            try:
                while True:
                    processed = process_pending_items(
                        limit=options["limit"],
                        immediate_only=True,
                    )
                    if processed == 0:
                        time.sleep(poll_interval)
            except KeyboardInterrupt:
                self.stdout.write("Outbox worker stopped.")
            return

        processed = process_pending_items(options["limit"])
        self.stdout.write(self.style.SUCCESS(f"Processed {processed} outbox items"))

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ingestion", "0003_detectionevent_image_uris"),
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="PersonDetectionEvent",
            fields=[
                ("event_id", models.UUIDField(primary_key=True, serialize=False)),
                ("camera_id", models.CharField(max_length=128)),
                ("timestamp", models.DateTimeField()),
                (
                    "similarity",
                    models.DecimalField(decimal_places=4, max_digits=5, null=True),
                ),
                (
                    "person_image_uri",
                    models.CharField(blank=True, max_length=1024, null=True),
                ),
                (
                    "face_image_uri",
                    models.CharField(blank=True, max_length=1024, null=True),
                ),
                (
                    "person",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        to="users.person",
                    ),
                ),
            ],
        ),
    ]

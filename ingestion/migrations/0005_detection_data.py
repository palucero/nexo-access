from django.db import migrations, models


def migrate_detection_data(apps, schema_editor):
    DetectionEvent = apps.get_model("ingestion", "DetectionEvent")
    for event in DetectionEvent.objects.using(schema_editor.connection.alias).iterator():
        event.data = event.plate or None
        event.save(using=schema_editor.connection.alias, update_fields=["data"])


def restore_plates(apps, schema_editor):
    DetectionEvent = apps.get_model("ingestion", "DetectionEvent")
    for event in DetectionEvent.objects.using(schema_editor.connection.alias).iterator():
        event.plate = event.data if isinstance(event.data, str) else ""
        event.save(using=schema_editor.connection.alias, update_fields=["plate"])


class Migration(migrations.Migration):
    dependencies = [
        ("ingestion", "0004_detection_type_and_image"),
    ]

    operations = [
        migrations.AddField(
            model_name="detectionevent",
            name="data",
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.RunPython(migrate_detection_data, restore_plates),
        migrations.RemoveField(model_name="detectionevent", name="plate"),
    ]

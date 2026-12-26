from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ingestion", "0003_detectionevent_image_uris"),
    ]

    operations = [
        migrations.AddField(
            model_name="detectionevent",
            name="type",
            field=models.CharField(
                choices=[("vehicle", "Vehicle"), ("person", "Person")],
                default="vehicle",
                max_length=7,
            ),
        ),
        migrations.AddField(
            model_name="detectionevent",
            name="image",
            field=models.BinaryField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="detectionevent",
            name="plate",
            field=models.CharField(blank=True, max_length=15),
        ),
    ]

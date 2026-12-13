from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ingestion", "0002_camera"),
    ]

    operations = [
        migrations.AddField(
            model_name="detectionevent",
            name="plate_image_uri",
            field=models.CharField(blank=True, max_length=1024),
        ),
        migrations.AddField(
            model_name="detectionevent",
            name="vehicle_image_uri",
            field=models.CharField(blank=True, max_length=1024),
        ),
    ]

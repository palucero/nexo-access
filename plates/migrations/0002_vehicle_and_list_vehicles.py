import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("plates", "0001_initial"),
    ]

    operations = [
        migrations.RenameModel(
            old_name="Plate",
            new_name="Vehicle",
        ),
        migrations.AddField(
            model_name="vehicle",
            name="make",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="vehicle",
            name="model",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="vehicle",
            name="color",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.CreateModel(
            name="ListVehicles",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("name", models.CharField(max_length=128, unique=True)),
                (
                    "vehicles",
                    models.ManyToManyField(
                        blank=True,
                        related_name="vehicle_lists",
                        to="plates.vehicle",
                    ),
                ),
            ],
        ),
    ]

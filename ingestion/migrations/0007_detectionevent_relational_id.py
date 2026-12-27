from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ingestion", "0006_merge_detection_branches"),
    ]

    operations = [
        migrations.AddField(
            model_name="detectionevent",
            name="relational_id",
            field=models.CharField(blank=True, db_index=True, max_length=128),
        ),
    ]

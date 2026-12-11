from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("actuators", "0004_tasmotaaction_run_immediately"),
        ("rules", "0002_vehicle_list_and_run_immediately"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="tasmotaaction",
            name="run_immediately",
        ),
    ]

import django.db.models.deletion
from django.db import migrations, models


def migrate_rules_to_vehicle_lists(apps, schema_editor):
    ActivationRule = apps.get_model("rules", "ActivationRule")
    ListVehicles = apps.get_model("plates", "ListVehicles")
    TasmotaAction = apps.get_model("actuators", "TasmotaAction")

    for rule in ActivationRule.objects.all().iterator():
        vehicle_list = ListVehicles.objects.create(
            name=f"Migrated rule {rule.pk}",
        )
        vehicle_list.vehicles.add(rule.plate_id)
        action = TasmotaAction.objects.get(pk=rule.action_id)
        rule.vehicle_list_id = vehicle_list.pk
        rule.run_immediately = action.run_immediately
        rule.save(update_fields=["vehicle_list", "run_immediately"])


class Migration(migrations.Migration):

    dependencies = [
        ("actuators", "0004_tasmotaaction_run_immediately"),
        ("plates", "0002_vehicle_and_list_vehicles"),
        ("rules", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="activationrule",
            name="vehicle_list",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="activation_rules",
                to="plates.listvehicles",
            ),
        ),
        migrations.AddField(
            model_name="activationrule",
            name="run_immediately",
            field=models.BooleanField(default=True),
        ),
        migrations.RunPython(migrate_rules_to_vehicle_lists, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="activationrule",
            name="vehicle_list",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="activation_rules",
                to="plates.listvehicles",
            ),
        ),
        migrations.RemoveField(
            model_name="activationrule",
            name="plate",
        ),
    ]

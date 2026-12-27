import uuid

from django.db import migrations, models
import fernet_fields.fields


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Person",
            fields=[
                (
                    "id",
                    models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False),
                ),
                ("name", models.CharField(max_length=128)),
                ("face_embedding", fernet_fields.fields.EncryptedTextField()),
            ],
        ),
    ]

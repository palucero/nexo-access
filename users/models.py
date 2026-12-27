import uuid

from django.db import models
from fernet_fields import EncryptedTextField


class Person(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128)
    face_embedding = EncryptedTextField()

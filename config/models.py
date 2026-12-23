from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class SystemParameters(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    face_match_min_similarity = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("1"))],
    )
    recent_events_page_size = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(100)],
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="system_parameters_singleton"),
            models.CheckConstraint(
                condition=Q(face_match_min_similarity__gte=0, face_match_min_similarity__lte=1),
                name="system_parameters_similarity_range",
            ),
            models.CheckConstraint(
                condition=Q(recent_events_page_size__gte=1, recent_events_page_size__lte=100),
                name="system_parameters_page_size_range",
            ),
        ]

    @classmethod
    def current(cls):
        parameters = cls.objects.filter(pk=1).first()
        if parameters is not None:
            return parameters
        return cls(
            pk=1,
            face_match_min_similarity=Decimal(str(settings.NEXO_FACE_MATCH_MIN_SIMILARITY)),
            recent_events_page_size=8,
        )

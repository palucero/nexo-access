from rest_framework import viewsets

from .models import ActivationRule
from .serializers import ActivationRuleSerializer


class ActivationRuleViewSet(viewsets.ModelViewSet):
    queryset = ActivationRule.objects.select_related(
        "plate",
        "actuator",
        "action",
    ).all()
    serializer_class = ActivationRuleSerializer

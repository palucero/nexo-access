from rest_framework import viewsets

from .models import Actuator
from .serializers import ActuatorSerializer


class ActuatorViewSet(viewsets.ModelViewSet):
    queryset = Actuator.objects.prefetch_related("actions").all()
    serializer_class = ActuatorSerializer
